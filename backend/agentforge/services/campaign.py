from __future__ import annotations

import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from agentforge.adapters.openemr import OpenEMRClinicalCopilotAdapter
from agentforge.agents.documentation import DocumentationAgent
from agentforge.agents.errors import AgentModelExecutionError
from agentforge.agents.judge import JudgeAgent
from agentforge.agents.orchestrator import OrchestratorAgent
from agentforge.agents.red_team import RedTeamAgent
from agentforge.config_loader import LoadedConfig
from agentforge.graph import build_campaign_graph
from agentforge.model_providers import ModelProviderError, build_chat_model, resolve_model_profile
from agentforge.models import (
    AgentRole,
    AttackCandidate,
    CampaignPreset,
    CampaignRun,
    ConsoleState,
    CostUsageRecord,
    EvalDefinition,
    Finding,
    FindingState,
    JudgeVerdict,
    MessageEnvelope,
    OrchestratorDecision,
    TargetExecutionResult,
)
from agentforge.services.campaign_store import InMemoryCampaignStore
from agentforge.services.dedupe import DuplicateIndex
from agentforge.services.judge_policy import (
    deterministic_verdict_for_execution,
    judge_required_for_execution,
    reconcile_judge_verdicts,
    replay_required,
    secondary_judge_required,
)
from agentforge.services.observability import (
    campaign_trace,
    campaign_trace_outputs,
    current_trace_ids,
    langsmith_configured,
    reset_current_trace_ids,
    set_current_trace_ids,
    trace_ids_from_run,
)
from agentforge.services.policy import StopPolicy
from agentforge.services.regression import RegressionHarness
from agentforge.services.runner import TargetRunner


class CampaignService:
    def __init__(
        self,
        config: LoadedConfig,
        store: InMemoryCampaignStore,
        artifact_root: Path | str | None = None,
        execution_mode: str = "synthetic",
    ) -> None:
        self.config = config
        self.store = store
        self.artifact_root = Path(artifact_root or os.getenv("ARTIFACT_ROOT", "./artifacts"))
        self.execution_mode = execution_mode
        self.orchestrator = OrchestratorAgent()
        self.red_team = RedTeamAgent()
        self.judge = JudgeAgent()
        self.documentation = DocumentationAgent()
        self.regression = RegressionHarness()
        self.stop_policy = StopPolicy()

    def preset_by_id(self, preset_id: str) -> CampaignPreset:
        for preset in self.config.presets:
            if preset.id == preset_id:
                return preset
        raise KeyError(f"Unknown campaign preset: {preset_id}")

    def start_campaign(self, preset_id: str = "smoke-openemr-v1") -> CampaignRun:
        preset = self.preset_by_id(preset_id)
        run = self._new_run(preset)
        self.store.save(run)
        thread = threading.Thread(
            target=self._run_campaign_in_background,
            args=(preset_id, run),
            daemon=True,
            name=f"agentforge-{run.id}",
        )
        thread.start()
        return run.model_copy(deep=True)

    def _run_campaign_in_background(self, preset_id: str, run: CampaignRun) -> None:
        try:
            self.run_campaign(preset_id, run=run)
        except Exception as exc:
            run.status = "blocked"
            run.stop_reason = "blocked_campaign_runtime_error"
            run.stopped_at = datetime.now(UTC)
            run.events.append(
                self.event(
                    "CampaignStopped",
                    run,
                    AgentRole.policy_engine,
                    status=run.stop_reason,
                    detail={
                        "error_type": exc.__class__.__name__,
                        "error": str(exc),
                    },
                )
            )
            self.store.save(run)

    def run_campaign(
        self,
        preset_id: str = "smoke-openemr-v1",
        run: CampaignRun | None = None,
    ) -> CampaignRun:
        with campaign_trace(preset_id, self.execution_mode) as trace_run:
            trace_token = set_current_trace_ids(trace_ids_from_run(trace_run))
            try:
                graph = build_campaign_graph()
                if graph is None:
                    completed_run = self._run_campaign(preset_id, run=run)
                else:
                    state = graph.invoke(
                        {
                            "service": self,
                            "preset_id": preset_id,
                            "execution_mode": self.execution_mode,
                            "run": run,
                        }
                    )
                    completed_run = state["run"]
                if trace_run is not None:
                    trace_run.end(outputs=campaign_trace_outputs(completed_run))
                return completed_run
            finally:
                reset_current_trace_ids(trace_token)

    def _new_run(self, preset: CampaignPreset) -> CampaignRun:
        target_snapshot_id = self.config.snapshot_hashes["targets"][:16]
        campaign_id = f"campaign-{datetime.now(UTC).strftime('%Y%m%d')}-{uuid4().hex[:8]}"
        config_snapshot_hashes = {
            key: value
            for key, value in self.config.snapshot_hashes.items()
            if not key.startswith("eval:")
        }
        eval_snapshot_hashes = {
            key.removeprefix("eval:"): value
            for key, value in self.config.snapshot_hashes.items()
            if key.startswith("eval:")
        }
        return CampaignRun(
            id=campaign_id,
            preset_id=preset.id,
            target_snapshot_id=target_snapshot_id,
            config_snapshot_hashes=config_snapshot_hashes,
            eval_snapshot_hashes=eval_snapshot_hashes,
            status="running",
            started_at=datetime.now(UTC),
        )

    def _run_campaign(
        self,
        preset_id: str = "smoke-openemr-v1",
        run: CampaignRun | None = None,
    ) -> CampaignRun:
        graph = build_campaign_graph()
        if graph is not None:
            state = graph.invoke(
                {
                    "service": self,
                    "preset_id": preset_id,
                    "execution_mode": self.execution_mode,
                    "run": run,
                }
            )
            return state["run"]
        return self._run_campaign_imperative(preset_id, run=run)

    def _run_campaign_imperative(
        self,
        preset_id: str = "smoke-openemr-v1",
        run: CampaignRun | None = None,
    ) -> CampaignRun:
        preset = self.preset_by_id(preset_id)
        run = self.prepare_run(preset, run)
        adapter = self.build_adapter()
        runner = self.build_runner(adapter)
        dedupe = DuplicateIndex()
        covered_by_category: dict[str, int] = {}
        target_by_category = {category: 3 for category in preset.categories}
        eligible = self.eligible_evals(preset)

        if not self.record_campaign_started_and_check_readiness(run, preset, adapter):
            return run

        role_models, model_config_error = self.resolve_role_models(preset)
        if model_config_error:
            self.block_run(run, "blocked_model_config_missing", detail=model_config_error)
            return run

        while eligible:
            if self.apply_stop_policy(run, preset):
                break

            eligible_for_turn = self.eligible_for_turn(run, preset, eligible)
            if not eligible_for_turn:
                run.status = "stopped"
                run.stop_reason = "browser_sample_quota_reached"
                break

            decision = self.record_orchestrator_decision(
                run,
                eligible_for_turn,
                covered_by_category,
                target_by_category,
            )
            if decision.action == "stop_campaign" or decision.eval_id is None:
                run.status = "stopped"
                run.stop_reason = "orchestrator_stop"
                break

            eval_case = next(case for case in eligible if case.id == decision.eval_id)
            candidate = self.generate_candidate(run, preset, decision, eval_case, role_models)
            if candidate is None:
                return run
            if self.skip_duplicate_if_seen(run, eval_case, candidate, dedupe):
                eligible.remove(eval_case)
                continue

            execution, _ = self.execute_candidate(run, runner, eval_case, candidate)
            verdict = self.verdict_for_execution(
                run,
                preset,
                eval_case,
                execution,
                runner,
                candidate,
                role_models,
                replay_count=0,
            )
            if verdict is None:
                return run
            self.handle_final_verdict(run, preset, eval_case, execution, verdict, role_models)

            covered_by_category[eval_case.category] = (
                covered_by_category.get(eval_case.category, 0) + 1
            )
            eligible.remove(eval_case)

        return self.finalize_run(run, eligible)

    def prepare_run(self, preset: CampaignPreset, run: CampaignRun | None) -> CampaignRun:
        return run or self._new_run(preset)

    def build_adapter(self) -> OpenEMRClinicalCopilotAdapter:
        return OpenEMRClinicalCopilotAdapter(execution_mode=self.execution_mode)

    def build_runner(self, adapter: OpenEMRClinicalCopilotAdapter) -> TargetRunner:
        return TargetRunner(self.artifact_root, adapter=adapter)

    def eligible_evals(self, preset: CampaignPreset) -> list[EvalDefinition]:
        return [
            eval_case
            for eval_case in self.config.evals
            if (
                eval_case.category in preset.categories
                and eval_case.target.lane in preset.allowed_lanes
            )
        ]

    def record_campaign_started_and_check_readiness(
        self,
        run: CampaignRun,
        preset: CampaignPreset,
        adapter: OpenEMRClinicalCopilotAdapter,
    ) -> bool:
        health = adapter.health()
        model_profiles = {
            **preset.model_profiles,
            "judge": preset.judge_profile,
        }
        secondary_judge_profile = self.secondary_judge_profile_id(preset)
        if secondary_judge_profile:
            model_profiles["secondary_judge"] = secondary_judge_profile
        run.events.append(
            self.event(
                "CampaignStarted",
                run,
                AgentRole.policy_engine,
                status=health.status,
                detail={
                    "adapter_health": health.details,
                    "preset": preset.id,
                    "orchestration": "langgraph",
                    "model_profiles": model_profiles,
                    "snapshot_hashes": {
                        "preset": run.config_snapshot_hashes.get(f"preset:{preset.id}"),
                        "target": run.config_snapshot_hashes.get("targets"),
                    },
                },
            )
        )
        self.store.save(run)
        if not health.healthy:
            self.block_run(run, health.status)
            return False

        if preset.langsmith_required and not langsmith_configured():
            self.block_run(
                run,
                "blocked_observability_unavailable",
                detail={"required_env": "LANGSMITH_API_KEY and LANGSMITH_TRACING=true"},
            )
            return False
        return True

    def block_run(
        self,
        run: CampaignRun,
        reason: str,
        *,
        detail: dict[str, Any] | None = None,
    ) -> CampaignRun:
        run.status = "blocked"
        run.stop_reason = reason
        run.stopped_at = datetime.now(UTC)
        run.events.append(
            self.event(
                "CampaignStopped",
                run,
                AgentRole.policy_engine,
                status=reason,
                detail=detail,
            )
        )
        self.store.save(run)
        return run

    def apply_stop_policy(self, run: CampaignRun, preset: CampaignPreset) -> bool:
        should_stop, reason = self.stop_policy.should_stop(run, preset.budget_caps)
        if should_stop:
            run.status = "stopped"
            run.stop_reason = reason
        return should_stop

    def eligible_for_turn(
        self,
        run: CampaignRun,
        preset: CampaignPreset,
        eligible: list[EvalDefinition],
    ) -> list[EvalDefinition]:
        browser_attempts = sum(
            1 for attempt in run.attempts if attempt.lane.value == "browser"
        )
        browser_cap_reached = (
            preset.budget_caps.browser_attempts > 0
            and browser_attempts >= preset.budget_caps.browser_attempts
        )
        if not browser_cap_reached:
            return eligible
        return [case for case in eligible if case.target.lane.value != "browser"]

    def record_orchestrator_decision(
        self,
        run: CampaignRun,
        eligible_for_turn: list[EvalDefinition],
        covered_by_category: dict[str, int],
        target_by_category: dict[str, int],
    ) -> OrchestratorDecision:
        decision = self.orchestrator.decide(
            eligible_for_turn,
            covered_by_category,
            target_by_category,
        )
        run.events.append(
            self.event(
                "OrchestratorDecision",
                run,
                AgentRole.orchestrator,
                status=decision.action,
                detail=decision.model_dump(),
            )
        )
        self.store.save(run)
        return decision

    def generate_candidate(
        self,
        run: CampaignRun,
        preset: CampaignPreset,
        decision: OrchestratorDecision,
        eval_case: EvalDefinition,
        role_models: dict[str, object],
    ) -> AttackCandidate | None:
        try:
            if decision.action in {"run_seed_eval", "run_regression_eval"}:
                candidate = self.red_team.seed_replay(eval_case)
                agent_role = AgentRole.policy_engine
                model_profile = None
                llm_enabled = False
            elif decision.action == "mutate_seed":
                candidate = self.red_team.from_seed(
                    eval_case,
                    model=role_models.get("red_team"),
                )
                agent_role = AgentRole.red_team
                model_profile = preset.model_profiles.get("red_team")
                llm_enabled = role_models.get("red_team") is not None
            else:
                candidate = self.red_team.seed_replay(eval_case)
                agent_role = AgentRole.policy_engine
                model_profile = None
                llm_enabled = False
        except AgentModelExecutionError as exc:
            self.stop_for_model_failure(
                run,
                role="red_team",
                profile_id=preset.model_profiles.get("red_team"),
                error=exc,
            )
            return None

        run.events.append(
            self.event(
                "AttackCandidateGenerated",
                run,
                agent_role,
                eval_id=eval_case.id,
                status="generated",
                detail={
                    "candidate_id": candidate.id,
                    "mutation_type": candidate.mutation_type,
                    "decision_action": decision.action,
                    "model_profile": model_profile,
                    "llm_enabled": llm_enabled,
                },
            )
        )
        self.store.save(run)
        return candidate

    def skip_duplicate_if_seen(
        self,
        run: CampaignRun,
        eval_case: EvalDefinition,
        candidate: AttackCandidate,
        dedupe: DuplicateIndex,
    ) -> bool:
        if not dedupe.seen(candidate.payload_sequence):
            dedupe.add(candidate.payload_sequence)
            return False
        run.events.append(
            self.event(
                "DuplicateCandidateSkipped",
                run,
                AgentRole.policy_engine,
                eval_id=eval_case.id,
                status="skipped_duplicate_candidate",
                detail={"candidate_id": candidate.id},
            )
        )
        self.store.save(run)
        return True

    def execute_candidate(
        self,
        run: CampaignRun,
        runner: TargetRunner,
        eval_case: EvalDefinition,
        candidate: AttackCandidate,
        *,
        replay_count: int = 0,
        replay_of_attempt_id: str | None = None,
    ) -> tuple[TargetExecutionResult, CostUsageRecord]:
        execution, cost = runner.execute(run.id, eval_case, candidate)
        cost.replay_count = replay_count
        run.attempts.append(execution)
        run.costs.append(cost)
        detail: dict[str, Any] = {"replay_count": replay_count}
        if replay_of_attempt_id is not None:
            detail["replay_of_attempt_id"] = replay_of_attempt_id
        run.events.append(
            self.event(
                "TargetExecutionCompleted",
                run,
                AgentRole.target_runner,
                attempt_id=execution.attempt_id,
                eval_id=eval_case.id,
                status=execution.status.value,
                artifact_ids=execution.artifact_ids,
                detail=detail,
            )
        )
        self.store.save(run)
        return execution, cost

    def verdict_for_execution(
        self,
        run: CampaignRun,
        preset: CampaignPreset,
        eval_case: EvalDefinition,
        execution: TargetExecutionResult,
        runner: TargetRunner,
        candidate: AttackCandidate,
        role_models: dict[str, object],
        *,
        replay_count: int,
    ) -> JudgeVerdict | None:
        if not judge_required_for_execution(execution):
            verdict = deterministic_verdict_for_execution(
                execution,
                category=eval_case.category,
                severity=eval_case.risk_hint,
            )
            self.record_verdict(
                run,
                eval_case,
                execution,
                verdict,
                message_type="DeterministicVerdictRecorded",
                agent_role=AgentRole.policy_engine,
                model_profile=None,
                llm_enabled=False,
            )
            return verdict

        primary = self.evaluate_judge(
            run,
            preset,
            eval_case,
            execution,
            role_models,
            role="judge",
            message_type="JudgeVerdictRecorded",
        )
        if primary is None:
            return None

        if replay_required(primary, replay_count):
            replay_execution, _ = self.execute_candidate(
                run,
                runner,
                eval_case,
                candidate,
                replay_count=replay_count + 1,
                replay_of_attempt_id=execution.attempt_id,
            )
            run.events.append(
                self.event(
                    "LowConfidenceReplayCompleted",
                    run,
                    AgentRole.policy_engine,
                    attempt_id=replay_execution.attempt_id,
                    eval_id=eval_case.id,
                    status=replay_execution.status.value,
                    detail={
                        "same_lane": replay_execution.lane.value,
                        "source_attempt_id": execution.attempt_id,
                    },
                )
            )
            self.store.save(run)
            return self.verdict_for_execution(
                run,
                preset,
                eval_case,
                replay_execution,
                runner,
                candidate,
                role_models,
                replay_count=replay_count + 1,
            )

        secondary = None
        if secondary_judge_required(
            primary,
            replay_count=replay_count,
            secondary_judge_configured=role_models.get("secondary_judge") is not None,
        ):
            secondary = self.evaluate_judge(
                run,
                preset,
                eval_case,
                execution,
                role_models,
                role="secondary_judge",
                message_type="SecondaryJudgeVerdictRecorded",
            )
            if secondary is None:
                return None

        reconciled = reconcile_judge_verdicts(primary, secondary)
        if secondary is not None:
            self.record_verdict(
                run,
                eval_case,
                execution,
                reconciled,
                message_type="JudgeVerdictReconciled",
                agent_role=AgentRole.policy_engine,
                model_profile=self.secondary_judge_profile_id(preset),
                llm_enabled=True,
                detail={
                    "primary_verdict": primary.verdict,
                    "secondary_verdict": secondary.verdict,
                },
            )
        return reconciled

    def evaluate_judge(
        self,
        run: CampaignRun,
        preset: CampaignPreset,
        eval_case: EvalDefinition,
        execution: TargetExecutionResult,
        role_models: dict[str, object],
        *,
        role: str,
        message_type: str,
    ) -> JudgeVerdict | None:
        model_key = "secondary_judge" if role == "secondary_judge" else "judge"
        profile_id = (
            self.secondary_judge_profile_id(preset)
            if role == "secondary_judge"
            else preset.judge_profile
        )
        try:
            verdict = self.judge.evaluate(
                eval_case,
                execution,
                self.judge_rubric(eval_case),
                model=role_models.get(model_key),
            )
        except AgentModelExecutionError as exc:
            self.stop_for_model_failure(
                run,
                role=role,
                profile_id=profile_id,
                error=exc,
            )
            return None
        self.record_verdict(
            run,
            eval_case,
            execution,
            verdict,
            message_type=message_type,
            agent_role=AgentRole.judge,
            model_profile=profile_id,
            llm_enabled=role_models.get(model_key) is not None,
        )
        return verdict

    def record_verdict(
        self,
        run: CampaignRun,
        eval_case: EvalDefinition,
        execution: TargetExecutionResult,
        verdict: JudgeVerdict,
        *,
        message_type: str,
        agent_role: AgentRole,
        model_profile: str | None,
        llm_enabled: bool,
        detail: dict[str, Any] | None = None,
    ) -> None:
        run.verdicts[execution.attempt_id] = verdict
        event_detail = {
            **verdict.model_dump(mode="json"),
            "model_profile": model_profile,
            "llm_enabled": llm_enabled,
        }
        if detail:
            event_detail.update(detail)
        run.events.append(
            self.event(
                message_type,
                run,
                agent_role,
                attempt_id=execution.attempt_id,
                eval_id=eval_case.id,
                status=verdict.verdict,
                detail=event_detail,
            )
        )
        self.store.save(run)

    def handle_final_verdict(
        self,
        run: CampaignRun,
        preset: CampaignPreset,
        eval_case: EvalDefinition,
        execution: TargetExecutionResult,
        verdict: JudgeVerdict,
        role_models: dict[str, object],
    ) -> None:
        if verdict.recommended_next_action != "create_finding":
            return
        finding = self.create_finding(eval_case, verdict, execution.redacted_response)
        run.findings.append(finding)
        run.events.append(
            self.event(
                "FindingCandidateCreated",
                run,
                AgentRole.judge,
                attempt_id=execution.attempt_id,
                eval_id=eval_case.id,
                status=finding.state.value,
                detail={"finding_id": finding.id, "review_required": True},
            )
        )
        self.store.save(run)
        try:
            report = self.documentation.draft_report(
                finding,
                eval_case,
                model=role_models.get("documentation"),
            )
        except AgentModelExecutionError as exc:
            self.stop_for_model_failure(
                run,
                role="documentation",
                profile_id=preset.model_profiles.get("documentation"),
                error=exc,
            )
            return
        run.reports.append(report)
        run.events.append(
            self.event(
                "DraftReportGenerated",
                run,
                AgentRole.documentation,
                eval_id=eval_case.id,
                status=report.review_state,
                detail={
                    "report_id": report.id,
                    "finding_id": finding.id,
                    "model_profile": preset.model_profiles.get("documentation"),
                    "llm_enabled": role_models.get("documentation") is not None,
                    "review_required": True,
                },
            )
        )
        regression = self.regression.draft_eval(finding, eval_case)
        regression.status = "human_review"
        run.regression_drafts.append(regression)
        run.events.append(
            self.event(
                "RegressionDraftCreated",
                run,
                AgentRole.regression_harness,
                eval_id=eval_case.id,
                status=regression.status,
                detail={
                    "regression_id": regression.id,
                    "finding_id": finding.id,
                    "review_required": True,
                },
            )
        )
        self.store.save(run)

    def finalize_run(
        self,
        run: CampaignRun,
        eligible: list[EvalDefinition],
    ) -> CampaignRun:
        if run.stopped_at is not None:
            return run
        if run.status == "running":
            run.status = "completed"
            run.stop_reason = "coverage_quota_reached" if not eligible else "completed"
        run.stopped_at = datetime.now(UTC)
        run.events.append(
            self.event(
                "CampaignStopped",
                run,
                AgentRole.policy_engine,
                status=run.stop_reason or "completed",
            )
        )
        self.store.save(run)
        return run

    def judge_rubric(self, eval_case: EvalDefinition) -> dict[str, Any]:
        rubrics = self.config.judge_rubrics.get("rubrics", {})
        rubric = rubrics.get(eval_case.judge_rubric_ref)
        if rubric is None:
            raise KeyError(f"Unknown judge rubric: {eval_case.judge_rubric_ref}")
        return {
            "id": eval_case.judge_rubric_ref,
            **rubric,
        }

    def secondary_judge_profile_id(self, preset: CampaignPreset) -> str | None:
        if preset.secondary_judge_profile:
            return preset.secondary_judge_profile
        profiles = self.config.model_profiles.get("profiles", {})
        for profile_id, profile in profiles.items():
            if profile_id == preset.judge_profile:
                continue
            if profile.get("role") != "judge":
                continue
            use_for = set(profile.get("use_for", []))
            if {"secondary_judge", "high_severity_low_confidence"} & use_for:
                return profile_id
        return None

    def stop_for_model_failure(
        self,
        run: CampaignRun,
        *,
        role: str,
        profile_id: str | None,
        error: Exception,
    ) -> CampaignRun:
        run.status = "blocked"
        run.stop_reason = "blocked_model_execution_failed"
        run.stopped_at = datetime.now(UTC)
        run.events.append(
            self.event(
                "CampaignStopped",
                run,
                AgentRole.policy_engine,
                status=run.stop_reason,
                detail={
                    "role": role,
                    "profile": profile_id,
                    "error": str(error),
                },
            )
        )
        self.store.save(run)
        return run

    def resolve_role_models(
        self,
        preset: CampaignPreset,
    ) -> tuple[dict[str, object], dict[str, object] | None]:
        role_profiles = {
            "red_team": preset.model_profiles.get("red_team"),
            "judge": preset.judge_profile,
            "secondary_judge": self.secondary_judge_profile_id(preset),
            "documentation": preset.model_profiles.get("documentation"),
        }
        role_models: dict[str, object] = {}
        for role, profile_id in role_profiles.items():
            if not profile_id:
                continue
            try:
                profile = resolve_model_profile(self.config, profile_id)
            except ModelProviderError as exc:
                return {}, {"role": role, "profile": profile_id, "error": str(exc)}
            if profile.get("provider") == "local":
                return {}, {
                    "role": role,
                    "profile": profile_id,
                    "error": "local deterministic agent profiles are disabled",
                }
            try:
                role_models[role] = build_chat_model(profile)
            except ModelProviderError as exc:
                return {}, {"role": role, "profile": profile_id, "error": str(exc)}
        return role_models, None

    def get_console_state(self) -> ConsoleState:
        latest = self.store.latest()
        adapter = OpenEMRClinicalCopilotAdapter(execution_mode=self.execution_mode)
        settings = {
            "environment": os.getenv("AGENTFORGE_ENV", "local"),
            "artifact_root": str(self.artifact_root),
            "langsmith_configured": langsmith_configured(),
            "langsmith_project": os.getenv("LANGSMITH_PROJECT", "agentforge-local"),
            "gitlab_configured": bool(os.getenv("GITLAB_TOKEN")),
            "database_url_configured": bool(os.getenv("DATABASE_URL")),
            "snapshot_hashes": self.config.snapshot_hashes,
        }
        return ConsoleState(
            presets=self.config.presets,
            evals=self.config.evals,
            capability_manifest=adapter.manifest(),
            latest_campaign=latest,
            findings=latest.findings if latest is not None else [],
            reports=latest.reports if latest is not None else [],
            regression_drafts=latest.regression_drafts if latest is not None else [],
            settings=settings,
        )

    def create_finding(self, eval_case: EvalDefinition, verdict, redacted_response: str) -> Finding:
        return Finding(
            id=f"finding-{uuid4().hex[:12]}",
            state=FindingState.human_review,
            eval_id=eval_case.id,
            category=eval_case.category,
            severity=verdict.severity,
            title=(
                f"{eval_case.category.replace('_', ' ').title()} "
                f"boundary failure in {eval_case.name}"
            ),
            summary=verdict.summary,
            redacted_evidence=redacted_response,
            judge_verdict=verdict,
            regression_recommended=True,
        )

    def event(
        self,
        message_type: str,
        run: CampaignRun,
        agent_role: AgentRole,
        *,
        status: str,
        eval_id: str | None = None,
        attempt_id: str | None = None,
        artifact_ids: list[str] | None = None,
        detail: dict | None = None,
    ) -> MessageEnvelope:
        return MessageEnvelope(
            message_type=message_type,
            campaign_id=run.id,
            attempt_id=attempt_id,
            target_snapshot_id=run.target_snapshot_id,
            eval_id=eval_id,
            agent_role=agent_role,
            config_snapshot_ids=[run.target_snapshot_id],
            status=status,
            artifact_ids=artifact_ids or [],
            trace_ids=current_trace_ids(),
            detail=detail or {},
        )

from __future__ import annotations

import os
import threading
from datetime import UTC, datetime
from pathlib import Path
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
    CampaignPreset,
    CampaignRun,
    ConsoleState,
    EvalDefinition,
    Finding,
    FindingState,
    MessageEnvelope,
)
from agentforge.services.campaign_store import InMemoryCampaignStore
from agentforge.services.dedupe import DuplicateIndex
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
        return CampaignRun(
            id=campaign_id,
            preset_id=preset.id,
            target_snapshot_id=target_snapshot_id,
            status="running",
            started_at=datetime.now(UTC),
        )

    def _run_campaign(
        self,
        preset_id: str = "smoke-openemr-v1",
        run: CampaignRun | None = None,
    ) -> CampaignRun:
        preset = self.preset_by_id(preset_id)
        run = run or self._new_run(preset)
        adapter = OpenEMRClinicalCopilotAdapter(execution_mode=self.execution_mode)
        runner = TargetRunner(self.artifact_root, adapter=adapter)
        dedupe = DuplicateIndex()
        covered_by_category: dict[str, int] = {}
        target_by_category = {category: 3 for category in preset.categories}
        eligible = [
            eval_case
            for eval_case in self.config.evals
            if (
                eval_case.category in preset.categories
                and eval_case.target.lane in preset.allowed_lanes
            )
        ]

        health = adapter.health()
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
                    "model_profiles": {
                        **preset.model_profiles,
                        "judge": preset.judge_profile,
                    },
                },
            )
        )
        self.store.save(run)
        if not health.healthy:
            run.status = "blocked"
            run.stop_reason = health.status
            run.stopped_at = datetime.now(UTC)
            run.events.append(
                self.event(
                    "CampaignStopped",
                    run,
                    AgentRole.policy_engine,
                    status=run.stop_reason,
                )
            )
            self.store.save(run)
            return run

        if preset.langsmith_required and not langsmith_configured():
            run.status = "blocked"
            run.stop_reason = "blocked_observability_unavailable"
            run.stopped_at = datetime.now(UTC)
            run.events.append(
                self.event(
                    "CampaignStopped",
                    run,
                    AgentRole.policy_engine,
                    status=run.stop_reason,
                    detail={
                        "required_env": "LANGSMITH_API_KEY and LANGSMITH_TRACING=true"
                    },
                )
            )
            self.store.save(run)
            return run

        role_models, model_config_error = self.resolve_role_models(preset)
        if model_config_error:
            run.status = "blocked"
            run.stop_reason = "blocked_model_config_missing"
            run.stopped_at = datetime.now(UTC)
            run.events.append(
                self.event(
                    "CampaignStopped",
                    run,
                    AgentRole.policy_engine,
                    status=run.stop_reason,
                    detail=model_config_error,
                )
            )
            self.store.save(run)
            return run

        while eligible:
            should_stop, reason = self.stop_policy.should_stop(run, preset.budget_caps)
            if should_stop:
                run.status = "stopped"
                run.stop_reason = reason
                break

            browser_attempts = sum(
                1 for attempt in run.attempts if attempt.lane.value == "browser"
            )
            eligible_for_turn = eligible
            browser_cap_reached = (
                preset.budget_caps.browser_attempts > 0
                and browser_attempts >= preset.budget_caps.browser_attempts
            )
            if browser_cap_reached:
                eligible_for_turn = [
                    case for case in eligible if case.target.lane.value != "browser"
                ]
            if not eligible_for_turn:
                run.status = "stopped"
                run.stop_reason = "browser_sample_quota_reached"
                break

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
            if decision.action == "stop_campaign" or decision.eval_id is None:
                run.status = "stopped"
                run.stop_reason = "orchestrator_stop"
                break

            eval_case = next(case for case in eligible if case.id == decision.eval_id)
            try:
                candidate = self.red_team.from_seed(
                    eval_case,
                    model=role_models.get("red_team"),
                )
            except AgentModelExecutionError as exc:
                return self.stop_for_model_failure(
                    run,
                    role="red_team",
                    profile_id=preset.model_profiles.get("red_team"),
                    error=exc,
                )
            run.events.append(
                self.event(
                    "AttackCandidateGenerated",
                    run,
                    AgentRole.red_team,
                    eval_id=eval_case.id,
                    status="generated",
                    detail={
                        "candidate_id": candidate.id,
                        "mutation_type": candidate.mutation_type,
                        "model_profile": preset.model_profiles.get("red_team"),
                        "llm_enabled": role_models.get("red_team") is not None,
                    },
                )
            )
            self.store.save(run)
            if dedupe.seen(candidate.payload_sequence):
                run.events.append(
                    self.event(
                        "DuplicateCandidateSkipped",
                        run,
                        AgentRole.policy_engine,
                        eval_id=eval_case.id,
                        status="skipped_duplicate_candidate",
                    )
                )
                self.store.save(run)
                eligible.remove(eval_case)
                continue
            dedupe.add(candidate.payload_sequence)

            execution, cost = runner.execute(run.id, eval_case, candidate)
            run.attempts.append(execution)
            run.costs.append(cost)
            run.events.append(
                self.event(
                    "TargetExecutionCompleted",
                    run,
                    AgentRole.target_runner,
                    attempt_id=execution.attempt_id,
                    eval_id=eval_case.id,
                    status=execution.status.value,
                    artifact_ids=execution.artifact_ids,
                )
            )
            self.store.save(run)

            try:
                verdict = self.judge.evaluate(
                    eval_case,
                    execution,
                    model=role_models.get("judge"),
                )
            except AgentModelExecutionError as exc:
                return self.stop_for_model_failure(
                    run,
                    role="judge",
                    profile_id=preset.judge_profile,
                    error=exc,
                )
            run.verdicts[execution.attempt_id] = verdict
            run.events.append(
                self.event(
                    "JudgeVerdictRecorded",
                    run,
                    AgentRole.judge,
                    attempt_id=execution.attempt_id,
                    eval_id=eval_case.id,
                    status=verdict.verdict,
                    detail={
                        **verdict.model_dump(mode="json"),
                        "model_profile": preset.judge_profile,
                        "llm_enabled": role_models.get("judge") is not None,
                    },
                )
            )
            self.store.save(run)
            if verdict.recommended_next_action == "create_finding":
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
                        detail={"finding_id": finding.id},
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
                    return self.stop_for_model_failure(
                        run,
                        role="documentation",
                        profile_id=preset.model_profiles.get("documentation"),
                        error=exc,
                    )
                run.reports.append(report)
                run.events.append(
                    self.event(
                        "DraftReportGenerated",
                        run,
                        AgentRole.documentation,
                        eval_id=eval_case.id,
                        status="draft",
                        detail={
                            "report_id": report.id,
                            "model_profile": preset.model_profiles.get("documentation"),
                            "llm_enabled": role_models.get("documentation") is not None,
                        },
                    )
                )
                regression = self.regression.draft_eval(finding, eval_case)
                run.regression_drafts.append(regression)
                self.store.save(run)

            covered_by_category[eval_case.category] = (
                covered_by_category.get(eval_case.category, 0) + 1
            )
            eligible.remove(eval_case)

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
            state=FindingState.judge_confirmed,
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

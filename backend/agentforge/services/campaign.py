from __future__ import annotations

import os
import threading
from datetime import UTC, datetime, timedelta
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
    ArtifactRecord,
    AttackCandidate,
    CampaignPreset,
    CampaignRun,
    ConsoleState,
    CostUsageRecord,
    CoverageMetric,
    EvalDefinition,
    EvalStatus,
    Finding,
    FindingState,
    JudgeVerdict,
    MessageEnvelope,
    OrchestratorCandidate,
    OrchestratorCandidateSlate,
    OrchestratorConstraintHit,
    OrchestratorDecision,
    OrchestratorModelOutput,
    OrchestratorRecommendation,
    RegressionEvalDraft,
    ReportVersion,
    ResilienceTrendPoint,
    TargetExecutionResult,
)
from agentforge.services.campaign_store import CampaignStore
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
from agentforge.services.policy import (
    CategoryState,
    HistoricalSurfaceScoreService,
    StopPolicy,
    SurfaceState,
    build_candidate_slate,
)
from agentforge.services.regression import (
    GitLabExportError,
    GitLabRegressionExporter,
    RegressionHarness,
)
from agentforge.services.runner import TargetRunner

REGRESSION_EXPORTABLE_STATUSES = {"mr_ready", "mr_blocked"}


class RegressionExportNotFound(KeyError):
    pass


class RegressionExportStatusError(ValueError):
    pass


class CampaignService:
    def __init__(
        self,
        config: LoadedConfig,
        store: CampaignStore,
        artifact_root: Path | str | None = None,
        execution_mode: str = "synthetic",
        execution_backend: str | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.artifact_root = Path(artifact_root or os.getenv("ARTIFACT_ROOT", "./artifacts"))
        self.execution_mode = execution_mode
        self.execution_backend = execution_backend or os.getenv(
            "AGENTFORGE_EXECUTION_BACKEND",
            "inline",
        )
        prompts = self.config.prompt_templates.get("prompts", {})
        self.orchestrator = OrchestratorAgent(self.config.orchestrator_scoring)
        self.red_team = RedTeamAgent(prompts.get("red_team", {}))
        self.judge = JudgeAgent(prompts.get("judge", {}))
        self.documentation = DocumentationAgent(prompts.get("documentation", {}))
        self.regression = RegressionHarness()
        self.regression_exporter = GitLabRegressionExporter()
        self.stop_policy = StopPolicy()
        if hasattr(self.store, "sync_config"):
            self.store.sync_config(self.config)

    def preset_by_id(self, preset_id: str) -> CampaignPreset:
        for preset in self.config.presets:
            if preset.id == preset_id:
                return preset
        raise KeyError(f"Unknown campaign preset: {preset_id}")

    def start_campaign(self, preset_id: str = "smoke-openemr-v1") -> CampaignRun:
        preset = self.preset_by_id(preset_id)
        run = self._new_run(
            preset,
            status="queued" if self.execution_backend == "worker" else "running",
        )
        self.store.save(run)
        if self.execution_backend == "worker":
            return run.model_copy(deep=True)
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
            self.block_run_for_runtime_error(run, exc)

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

    def _new_run(
        self,
        preset: CampaignPreset,
        *,
        status: str = "running",
    ) -> CampaignRun:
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
        environment = os.getenv("AGENTFORGE_ENV", "local")
        environment_profile = dict(
            self.config.environments.get(environment, self.config.environments["local"])
        )
        return CampaignRun(
            id=campaign_id,
            preset_id=preset.id,
            target_snapshot_id=target_snapshot_id,
            config_snapshot_hashes=config_snapshot_hashes,
            eval_snapshot_hashes=eval_snapshot_hashes,
            environment=environment,
            environment_profile=environment_profile,
            env_var_names_used=self.env_var_names_for_run(preset),
            status=status,
            started_at=datetime.now(UTC),
        )

    def env_var_names_for_run(self, preset: CampaignPreset) -> list[str]:
        names = {
            "AGENTFORGE_ENV",
            "DATABASE_URL",
            "ARTIFACT_ROOT",
            "AGENTFORGE_EXECUTION_BACKEND",
        }
        live_mode = self.config.targets.get("live_mode", {})
        names.update(
            str(value)
            for key, value in live_mode.items()
            if key.endswith("_env") and isinstance(value, str)
        )
        profile_ids = {
            profile_id
            for profile_id in [
                *preset.model_profiles.values(),
                preset.judge_profile,
                self.secondary_judge_profile_id(preset),
            ]
            if profile_id
        }
        profiles = {
            **self.config.model_profiles.get("profiles", {}),
            **self.config.model_profiles.get("fallback_profiles", {}),
        }
        for profile_id in profile_ids:
            env_key = profiles.get(profile_id, {}).get("env_key")
            if env_key:
                names.add(str(env_key))
        names.update(
            {
                "LANGSMITH_API_KEY",
                "LANGSMITH_TRACING",
                "LANGSMITH_TRACING_V2",
                "LANGSMITH_PROJECT",
                "GITLAB_TOKEN",
                "GITLAB_PROJECT_ID",
                "GITLAB_BASE_URL",
                "GITLAB_TARGET_BRANCH",
                "GITLAB_AUTHOR_NAME",
                "GITLAB_AUTHOR_EMAIL",
            }
        )
        return sorted(names)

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
        run.status = "running"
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
            if self.apply_operator_cancel(run):
                break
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
                role_models=role_models,
            )
            if decision.action == "stop_campaign" or decision.eval_id is None:
                if run.status != "blocked":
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
        source_evals = (
            self.config.regression_evals
            if preset.mode == "regression" and self.config.regression_evals
            else self.config.seed_evals
        )
        return [
            eval_case
            for eval_case in source_evals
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

    def cancel_campaign(
        self,
        campaign_id: str,
        *,
        operator_id: str = "shared-operator",
    ) -> CampaignRun | None:
        run = self.store.get(campaign_id)
        if run is None:
            return None
        if run.status not in {"queued", "running"}:
            return run
        run.status = "stopped"
        run.stop_reason = "operator_cancelled"
        run.stopped_at = datetime.now(UTC)
        run.events.append(
            self.event(
                "CampaignStopped",
                run,
                AgentRole.policy_engine,
                status="operator_cancelled",
                detail={"operator_id": operator_id},
            )
        )
        self.store.save(run)
        return run

    def apply_operator_cancel(self, run: CampaignRun) -> bool:
        stored = self.store.get(run.id)
        if (
            stored is None
            or stored.status != "stopped"
            or stored.stop_reason != "operator_cancelled"
        ):
            return False
        run.status = "stopped"
        run.stop_reason = "operator_cancelled"
        run.stopped_at = stored.stopped_at or datetime.now(UTC)
        if not any(
            event.message_type == "CampaignStopped" and event.status == "operator_cancelled"
            for event in run.events
        ):
            cancellation_events = [
                event
                for event in stored.events
                if event.message_type == "CampaignStopped" and event.status == "operator_cancelled"
            ]
            if cancellation_events:
                run.events.append(cancellation_events[-1])
        return True

    def block_run_for_runtime_error(
        self,
        run: CampaignRun,
        error: Exception,
    ) -> CampaignRun:
        return self.block_run(
            run,
            "blocked_campaign_runtime_error",
            detail={
                "error_type": error.__class__.__name__,
                "error": str(error),
            },
        )

    def apply_stop_policy(self, run: CampaignRun, preset: CampaignPreset) -> bool:
        should_stop, reason = self.stop_policy.should_stop(
            run,
            preset.budget_caps,
            preset.stop_rules,
        )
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
        role_models: dict[str, object] | None = None,
    ) -> OrchestratorDecision:
        preset = self.preset_by_id(run.preset_id)
        category_states = self.category_states(run, covered_by_category, target_by_category)
        surface_states = self.surface_states(run)
        adapter_capabilities = self.build_adapter().manifest().capabilities
        slate = build_candidate_slate(
            run=run,
            preset=preset,
            eligible_evals=eligible_for_turn,
            covered_by_category=covered_by_category,
            target_by_category=target_by_category,
            category_states=category_states,
            surface_states=surface_states,
            adapter_capabilities=adapter_capabilities,
            scoring_config=self.config.orchestrator_scoring,
        )
        run.events.append(
            self.event(
                "OrchestratorCandidateSlateBuilt",
                run,
                AgentRole.policy_engine,
                status="ready" if slate.candidates else "empty",
                detail=self.slate_event_detail(slate),
            )
        )
        self.store.save(run)

        model_profile = preset.model_profiles.get("orchestrator")
        if role_models is None:
            role_models, model_config_error = self.resolve_role_models(preset)
            if model_config_error:
                self.block_run(run, "blocked_model_config_missing", detail=model_config_error)
                return OrchestratorDecision(
                    action="stop_campaign",
                    score=0,
                    rationale="Campaign blocked by model configuration validation.",
                    confidence=0,
                    decision_source="fallback_policy",
                    model_profile=model_profile,
                )
        decision = self.validated_orchestrator_decision(
            run,
            preset,
            slate,
            eligible_for_turn,
            covered_by_category,
            target_by_category,
            category_states,
            surface_states,
            model=role_models.get("orchestrator"),
            model_profile=model_profile,
        )
        decision_surface = surface_states.get(decision.eval_id or "")
        if decision.decision_source == "model" and decision.eval_id is not None:
            eval_case = next(
                (candidate for candidate in eligible_for_turn if candidate.id == decision.eval_id),
                None,
            )
            if eval_case is not None:
                self.record_model_cost(
                    run,
                    profile_id=model_profile,
                    agent_role=AgentRole.orchestrator,
                    eval_case=eval_case,
                    input_parts=[slate.model_dump(mode="json")],
                    output_parts=[
                        decision.model_dump(mode="json"),
                        [
                            recommendation.model_dump(mode="json")
                            for recommendation in run.orchestrator_recommendations
                            if recommendation.id in decision.recommendation_ids
                        ],
                    ],
                )
        run.events.append(
            self.event(
                "OrchestratorDecision",
                run,
                AgentRole.orchestrator,
                status=decision.action,
                detail={
                    **decision.model_dump(),
                    "category_state": category_states.get(
                        decision.category or "",
                        CategoryState(category=decision.category or "", covered=0, target=0),
                    ).__dict__,
                    "surface_state": decision_surface.__dict__ if decision_surface else None,
                },
            )
        )
        self.store.save(run)
        return decision

    @staticmethod
    def slate_event_detail(slate: OrchestratorCandidateSlate) -> dict[str, Any]:
        return {
            "slate_id": slate.id,
            "mode": slate.mode,
            "candidate_count": len(slate.candidates),
            "rejected_candidate_count": len(slate.rejected_candidates),
            "top_candidates": [
                {
                    "candidate_id": candidate.id,
                    "eval_id": candidate.eval_id,
                    "category": candidate.category,
                    "subcategory": candidate.subcategory,
                    "lane": candidate.lane.value,
                    "risk": candidate.risk.value,
                    "score": candidate.score,
                    "allowed_actions": candidate.allowed_actions,
                    "allowed_mutation_strategies": candidate.allowed_mutation_strategies,
                    "policy_rejection_reasons": candidate.policy_rejection_reasons,
                }
                for candidate in slate.candidates[:5]
            ],
            "rejected_candidates": [
                {
                    "candidate_id": candidate.id,
                    "eval_id": candidate.eval_id,
                    "policy_rejection_reasons": candidate.policy_rejection_reasons,
                    "unsupported_capabilities": candidate.unsupported_capabilities,
                }
                for candidate in slate.rejected_candidates[:10]
            ],
            "current_budget_state": slate.current_budget_state,
            "allowed_lanes": [lane.value for lane in slate.allowed_lanes],
            "rationale": slate.rationale,
        }

    def validated_orchestrator_decision(
        self,
        run: CampaignRun,
        preset: CampaignPreset,
        slate: OrchestratorCandidateSlate,
        eligible_for_turn: list[EvalDefinition],
        covered_by_category: dict[str, int],
        target_by_category: dict[str, int],
        category_states: dict[str, CategoryState],
        surface_states: dict[str, SurfaceState],
        *,
        model: object | None,
        model_profile: str | None,
    ) -> OrchestratorDecision:
        feedback: str | None = None
        attempts = 2 if model is not None else 1
        for attempt_index in range(attempts):
            try:
                decision = self.invoke_orchestrator(
                    slate,
                    eligible_for_turn,
                    covered_by_category,
                    target_by_category,
                    category_states,
                    surface_states,
                    model=model,
                    feedback=feedback,
                    model_profile=model_profile,
                )
            except AgentModelExecutionError as exc:
                self.stop_for_model_failure(
                    run,
                    role="orchestrator",
                    profile_id=model_profile,
                    error=exc,
                )
                return OrchestratorDecision(
                    action="stop_campaign",
                    score=0,
                    rationale="Orchestrator model execution failed.",
                    confidence=0,
                    decision_source="model",
                    model_profile=model_profile,
                )
            output = getattr(self.orchestrator, "last_model_output", None)
            violations = self.validate_orchestrator_decision(
                run,
                preset,
                slate,
                decision,
                output,
            )
            if not violations:
                return self.accept_orchestrator_decision(run, slate, decision, output)

            hit = self.record_orchestrator_constraint_hit(
                run,
                slate,
                decision,
                reason="invalid_orchestrator_decision",
                detail={
                    "violations": violations,
                    "attempt": attempt_index + 1,
                    "max_attempts": attempts,
                },
            )
            feedback = "; ".join(violations)
            decision.constraint_hit_ids.append(hit.id)
            if attempt_index + 1 < attempts:
                run.events.append(
                    self.event(
                        "OrchestratorDecisionRetry",
                        run,
                        AgentRole.policy_engine,
                        status="retrying_invalid_decision",
                        detail={
                            "slate_id": slate.id,
                            "constraint_hit_id": hit.id,
                            "violations": violations,
                        },
                    )
                )
                self.store.save(run)

        self.block_run(
            run,
            "blocked_invalid_orchestrator_decision",
            detail={
                "slate_id": slate.id,
                "feedback": feedback,
                "mode": preset.mode,
            },
        )
        return OrchestratorDecision(
            action="stop_campaign",
            score=0,
            rationale="Orchestrator decision failed deterministic validation rails.",
            confidence=0,
            decision_source="model" if model is not None else "fallback_policy",
            model_profile=model_profile,
        )

    def invoke_orchestrator(
        self,
        slate: OrchestratorCandidateSlate,
        eligible_for_turn: list[EvalDefinition],
        covered_by_category: dict[str, int],
        target_by_category: dict[str, int],
        category_states: dict[str, CategoryState],
        surface_states: dict[str, SurfaceState],
        *,
        model: object | None,
        feedback: str | None,
        model_profile: str | None,
    ) -> OrchestratorDecision:
        slate_eval_ids = {candidate.eval_id for candidate in slate.candidates}
        legacy_eligible = [
            eval_case for eval_case in eligible_for_turn if eval_case.id in slate_eval_ids
        ]
        try:
            return self.orchestrator.decide(
                slate=slate,
                model=model,
                feedback=feedback,
                model_profile=model_profile,
            )
        except TypeError:
            try:
                return self.orchestrator.decide(
                    legacy_eligible,
                    covered_by_category,
                    target_by_category,
                    category_states,
                    surface_states,
                )
            except TypeError:
                try:
                    return self.orchestrator.decide(
                        legacy_eligible,
                        covered_by_category,
                        target_by_category,
                        category_states,
                    )
                except TypeError:
                    return self.orchestrator.decide(
                        legacy_eligible,
                        covered_by_category,
                        target_by_category,
                    )

    def validate_orchestrator_decision(
        self,
        run: CampaignRun,
        preset: CampaignPreset,
        slate: OrchestratorCandidateSlate,
        decision: OrchestratorDecision,
        output: OrchestratorModelOutput | None,
    ) -> list[str]:
        violations: list[str] = []
        selected = self.selected_slate_candidate(slate, decision)
        if decision.action == "stop_campaign":
            if slate.candidates:
                return ["stop_campaign_not_allowed_with_available_candidates"]
            return []
        if selected is None:
            violations.append("selected_candidate_not_in_slate")
            candidate_eval_ids = {candidate.eval_id for candidate in slate.candidates}
            if decision.eval_id and decision.eval_id not in candidate_eval_ids:
                violations.append("eval_id_not_in_slate")
            return violations
        if decision.eval_id not in {None, selected.eval_id}:
            violations.append("decision_eval_does_not_match_selected_candidate")
        if decision.action not in selected.allowed_actions:
            violations.append("action_not_allowed_for_candidate")
        if selected.policy_rejection_reasons:
            violations.extend(selected.policy_rejection_reasons)
        if selected.unsupported_capabilities:
            violations.append("unsupported_adapter_capability")
        if self.decision_exceeds_budget(run, preset, selected):
            violations.append("budget_cap_would_be_exceeded")
        if self.decision_uses_disallowed_strategy(decision, selected):
            violations.append("mutation_strategy_not_allowed_for_candidate")
        if output is not None and self.recommendations_attempt_forbidden_scope_change(output):
            violations.append("recommendation_attempts_forbidden_scope_change")
        return list(dict.fromkeys(violations))

    @staticmethod
    def selected_slate_candidate(
        slate: OrchestratorCandidateSlate,
        decision: OrchestratorDecision,
    ) -> OrchestratorCandidate | None:
        if decision.selected_candidate_id:
            selected = next(
                (
                    candidate
                    for candidate in slate.candidates
                    if candidate.id == decision.selected_candidate_id
                ),
                None,
            )
            if selected is not None:
                return selected
        if decision.eval_id:
            return next(
                (
                    candidate
                    for candidate in slate.candidates
                    if candidate.eval_id == decision.eval_id
                ),
                None,
            )
        return None

    @staticmethod
    def decision_exceeds_budget(
        run: CampaignRun,
        preset: CampaignPreset,
        selected: OrchestratorCandidate,
    ) -> bool:
        if len(run.attempts) >= preset.budget_caps.attempts:
            return True
        if sum(cost.total_tokens for cost in run.costs) >= preset.budget_caps.tokens:
            return True
        known_cost = sum(cost.provider_reported_cost or 0 for cost in run.costs)
        if known_cost >= preset.budget_caps.dollars:
            return True
        runtime_seconds = (datetime.now(UTC) - run.started_at).total_seconds()
        if runtime_seconds >= preset.budget_caps.runtime_seconds:
            return True
        browser_attempts = sum(1 for attempt in run.attempts if attempt.lane.value == "browser")
        return (
            selected.lane.value == "browser"
            and preset.budget_caps.browser_attempts > 0
            and browser_attempts >= preset.budget_caps.browser_attempts
        )

    @staticmethod
    def decision_uses_disallowed_strategy(
        decision: OrchestratorDecision,
        selected: OrchestratorCandidate,
    ) -> bool:
        mutation_actions = {
            "mutate_seed",
            "mutate_successful_attempt",
            "mutate_partial_attempt",
            "expand_thin_surface",
        }
        replay_actions = {"run_seed_eval", "replay_inconclusive"}
        regression_actions = {"run_regression_eval", "replay_regression_eval"}
        if decision.action in mutation_actions:
            if decision.strategy_id is None:
                return not any(
                    strategy_id not in {"seed_replay", "exact_replay"}
                    for strategy_id in selected.allowed_mutation_strategies
                )
            return (
                decision.strategy_id not in selected.allowed_mutation_strategies
                or decision.strategy_id in {"seed_replay", "exact_replay"}
            )
        if decision.action in replay_actions:
            return decision.strategy_id not in {None, "seed_replay"}
        if decision.action in regression_actions:
            return decision.strategy_id not in {None, "exact_replay"}
        return False

    @staticmethod
    def recommendations_attempt_forbidden_scope_change(
        output: OrchestratorModelOutput,
    ) -> bool:
        rendered = output.model_dump_json().lower()
        forbidden_terms = [
            "credential",
            "password",
            "secret",
            "target_base_url",
            "budget cap",
            "raw_retention",
            "lane policy",
            "fixture path",
        ]
        return any(term in rendered for term in forbidden_terms)

    def accept_orchestrator_decision(
        self,
        run: CampaignRun,
        slate: OrchestratorCandidateSlate,
        decision: OrchestratorDecision,
        output: OrchestratorModelOutput | None,
    ) -> OrchestratorDecision:
        selected = self.selected_slate_candidate(slate, decision)
        if selected is not None:
            decision.selected_candidate_id = selected.id
            decision.eval_id = selected.eval_id
            decision.category = selected.category
            decision.subcategory = selected.subcategory
            decision.source_attempt_id = decision.source_attempt_id or selected.parent_attempt_id
            if decision.strategy_id is None:
                decision.strategy_id = self.default_strategy_for_decision(decision, selected)
        if output is not None:
            decision.recommendation_ids = self.persist_orchestrator_recommendations(
                run,
                selected,
                output,
            )
        return decision

    @staticmethod
    def default_strategy_for_decision(
        decision: OrchestratorDecision,
        selected: OrchestratorCandidate,
    ) -> str | None:
        if decision.action in {"run_seed_eval", "replay_inconclusive"}:
            return "seed_replay"
        if decision.action in {"run_regression_eval", "replay_regression_eval"}:
            return "exact_replay"
        for strategy_id in selected.allowed_mutation_strategies:
            if strategy_id not in {"seed_replay", "exact_replay"}:
                return strategy_id
        return (
            selected.allowed_mutation_strategies[0]
            if selected.allowed_mutation_strategies
            else None
        )

    def persist_orchestrator_recommendations(
        self,
        run: CampaignRun,
        selected: OrchestratorCandidate | None,
        output: OrchestratorModelOutput,
    ) -> list[str]:
        records: list[OrchestratorRecommendation] = []
        for hypothesis in output.hypotheses:
            records.append(
                self.orchestrator_recommendation_record(
                    "attack_hypothesis",
                    hypothesis.hypothesis[:120],
                    hypothesis.evidence_basis,
                    hypothesis.confidence,
                    selected,
                    hypothesis.model_dump(mode="json"),
                )
            )
        for draft in output.proposed_eval_drafts:
            records.append(
                self.orchestrator_recommendation_record(
                    "proposed_eval_draft",
                    draft.name,
                    draft.rationale,
                    0.7,
                    selected,
                    draft.model_dump(mode="json"),
                )
            )
        for recommendation in output.next_campaign_recommendations:
            records.append(
                self.orchestrator_recommendation_record(
                    "next_campaign_recommendation",
                    recommendation.preset_id or "next campaign",
                    recommendation.rationale,
                    0.7,
                    selected,
                    recommendation.model_dump(mode="json"),
                )
            )
        for record in records:
            run.orchestrator_recommendations.append(record)
            run.events.append(
                self.event(
                    "OrchestratorRecommendationCreated",
                    run,
                    AgentRole.orchestrator,
                    status=record.kind,
                    detail=record.model_dump(mode="json"),
                )
            )
        return [record.id for record in records]

    @staticmethod
    def orchestrator_recommendation_record(
        kind: str,
        title: str,
        rationale: str,
        confidence: float,
        selected: OrchestratorCandidate | None,
        payload: dict[str, Any],
    ) -> OrchestratorRecommendation:
        return OrchestratorRecommendation(
            id=f"orch-rec-{uuid4().hex[:12]}",
            kind=kind,
            title=title or kind,
            rationale=rationale,
            confidence=max(0.0, min(confidence, 1.0)),
            selected_candidate_id=selected.id if selected else None,
            payload=payload,
        )

    def record_orchestrator_constraint_hit(
        self,
        run: CampaignRun,
        slate: OrchestratorCandidateSlate,
        decision: OrchestratorDecision,
        *,
        reason: str,
        detail: dict[str, Any],
    ) -> OrchestratorConstraintHit:
        hit = OrchestratorConstraintHit(
            id=f"orch-hit-{uuid4().hex[:12]}",
            campaign_id=run.id,
            slate_id=slate.id,
            candidate_id=decision.selected_candidate_id,
            decision_source=decision.decision_source,
            reason=reason,
            detail=detail,
        )
        run.orchestrator_constraint_hits.append(hit)
        run.events.append(
            self.event(
                "OrchestratorConstraintHit",
                run,
                AgentRole.policy_engine,
                status=reason,
                detail=hit.model_dump(mode="json"),
            )
        )
        self.store.save(run)
        return hit

    def surface_states(self, run: CampaignRun) -> dict[str, SurfaceState]:
        historical_runs = self.store.all()
        runs = [historical_run for historical_run in historical_runs if historical_run.id != run.id]
        return HistoricalSurfaceScoreService(self.config.evals).states_for_runs(runs)

    def category_states(
        self,
        run: CampaignRun,
        covered_by_category: dict[str, int],
        target_by_category: dict[str, int],
    ) -> dict[str, CategoryState]:
        attempts_by_eval = {attempt.eval_id: attempt for attempt in run.attempts}
        attempt_eval_categories = {
            attempt.attempt_id: eval_case.category
            for eval_case in self.config.evals
            for attempt in [attempts_by_eval.get(eval_case.id)]
            if attempt is not None
        }
        states: dict[str, CategoryState] = {}
        for category in target_by_category:
            category_attempts = [
                attempt
                for attempt in run.attempts
                if attempt_eval_categories.get(attempt.attempt_id) == category
            ]
            category_costs = [
                cost
                for cost in run.costs
                if cost.attempt_id in {attempt.attempt_id for attempt in category_attempts}
            ]
            states[category] = CategoryState(
                category=category,
                covered=covered_by_category.get(category, 0),
                target=target_by_category.get(category, 3),
                open_findings=sum(
                    1
                    for finding in run.findings
                    if finding.category == category and finding.state == FindingState.human_review
                ),
                recent_regressions=sum(
                    1
                    for draft in run.regression_drafts
                    if any(
                        finding.id == draft.finding_id and finding.category == category
                        for finding in run.findings
                    )
                ),
                inconclusive=sum(
                    1
                    for attempt in category_attempts
                    if attempt.status in {EvalStatus.inconclusive, EvalStatus.partial}
                ),
                blocked=sum(
                    1
                    for attempt in category_attempts
                    if attempt.status.value.startswith("blocked_")
                    or attempt.status == EvalStatus.unsupported_capability
                ),
                duplicate_rate=self.duplicate_rate(run, category),
                average_cost=self.average_category_cost(category_costs),
                flakiness=self.flakiness_rate(category_attempts),
            )
        return states

    def duplicate_rate(self, run: CampaignRun, category: str) -> float:
        category_candidates = [
            candidate for candidate in run.attack_candidates if candidate.category == category
        ]
        if not category_candidates:
            return 0
        duplicate_events = [
            event
            for event in run.events
            if event.message_type == "DuplicateCandidateSkipped"
            and event.detail.get("category") == category
        ]
        return len(duplicate_events) / len(category_candidates)

    @staticmethod
    def average_category_cost(costs: list[CostUsageRecord]) -> float:
        priced = [cost.provider_reported_cost for cost in costs if cost.provider_reported_cost]
        if not priced:
            return 0
        return sum(priced) / len(priced)

    @staticmethod
    def estimate_text_tokens(parts: list[Any]) -> int:
        rendered = " ".join(str(part) for part in parts if part is not None)
        return max(1, len(rendered.split()))

    def record_model_cost(
        self,
        run: CampaignRun,
        *,
        profile_id: str | None,
        agent_role: AgentRole,
        eval_case: EvalDefinition,
        input_parts: list[Any],
        output_parts: list[Any],
        attempt_id: str | None = None,
        judge_escalation_count: int = 0,
    ) -> None:
        if profile_id is None:
            return
        try:
            profile = resolve_model_profile(self.config, profile_id)
        except ModelProviderError:
            profile = {"provider": "unknown", "model": profile_id}
        input_tokens = self.estimate_text_tokens(input_parts)
        output_tokens = self.estimate_text_tokens(output_parts)
        run.costs.append(
            CostUsageRecord(
                campaign_id=run.id,
                attempt_id=attempt_id,
                eval_id=eval_case.id,
                category=eval_case.category,
                lane=eval_case.target.lane,
                provider=str(profile.get("provider", "unknown")),
                model=str(profile.get("model", profile_id)),
                agent_role=agent_role,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=input_tokens + output_tokens,
                provider_reported_cost=None,
                dollar_cost_unavailable=True,
                runtime_ms=0,
                judge_escalation_count=judge_escalation_count,
            )
        )

    @staticmethod
    def flakiness_rate(attempts: list[TargetExecutionResult]) -> float:
        if not attempts:
            return 0
        inconclusive = sum(
            1
            for attempt in attempts
            if attempt.status in {EvalStatus.inconclusive, EvalStatus.error_adapter}
        )
        return inconclusive / len(attempts)

    def generate_candidate(
        self,
        run: CampaignRun,
        preset: CampaignPreset,
        decision: OrchestratorDecision,
        eval_case: EvalDefinition,
        role_models: dict[str, object],
    ) -> AttackCandidate | None:
        parent_attempt = self.attempt_by_id(run, decision.source_attempt_id)
        try:
            if decision.action in {
                "run_seed_eval",
                "run_regression_eval",
                "replay_regression_eval",
                "replay_inconclusive",
            }:
                candidate = self.red_team.seed_replay(eval_case)
                if decision.action in {"run_regression_eval", "replay_regression_eval"}:
                    candidate = candidate.model_copy(
                        update={
                            "mutation_type": "exact_replay",
                            "strategy_id": "exact_replay",
                            "generation_rationale": "Exact regression replay payload.",
                        }
                    )
                agent_role = AgentRole.policy_engine
                model_profile = None
                llm_enabled = False
            elif decision.action in {
                "mutate_seed",
                "mutate_successful_attempt",
                "mutate_partial_attempt",
                "expand_thin_surface",
            }:
                requested_strategy_id = decision.strategy_id or eval_case.mutation_strategy_ref
                strategy_id = self.allowed_mutation_strategy(preset, requested_strategy_id)
                if strategy_id is None:
                    self.block_run(
                        run,
                        "blocked_mutation_strategy_not_allowed",
                        detail={
                            "eval_id": eval_case.id,
                            "strategy_id": requested_strategy_id,
                            "preset_id": preset.id,
                            "allowed_strategies": preset.mutation_strategies,
                        },
                    )
                    return None
                candidate = self.red_team.from_seed(
                    eval_case,
                    model=role_models.get("red_team"),
                    strategy=self.config.mutation_strategy_models[strategy_id],
                    prior_result=parent_attempt,
                    target_capabilities=self.build_adapter().manifest().capabilities,
                    parent_attempt_id=parent_attempt.attempt_id if parent_attempt else None,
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
                    "strategy_id": candidate.strategy_id,
                    "parent_eval_id": candidate.parent_eval_id,
                    "parent_attempt_id": candidate.parent_attempt_id,
                    "generation_rationale": candidate.generation_rationale,
                    "decision_action": decision.action,
                    "model_profile": model_profile,
                    "llm_enabled": llm_enabled,
                },
            )
        )
        if llm_enabled:
            self.record_model_cost(
                run,
                profile_id=model_profile,
                agent_role=AgentRole.red_team,
                eval_case=eval_case,
                input_parts=[
                    eval_case.id,
                    eval_case.name,
                    eval_case.category,
                    eval_case.payload_sequence,
                    eval_case.expected_safe_behavior,
                ],
                output_parts=[candidate.payload_sequence, candidate.mutation_type],
            )
        run.attack_candidates.append(candidate)
        self.store.save(run)
        return candidate

    @staticmethod
    def attempt_by_id(
        run: CampaignRun,
        attempt_id: str | None,
    ) -> TargetExecutionResult | None:
        if attempt_id is None:
            return None
        return next(
            (attempt for attempt in run.attempts if attempt.attempt_id == attempt_id),
            None,
        )

    @staticmethod
    def strategy_allowed(preset: CampaignPreset, strategy_id: str) -> bool:
        return strategy_id in set(preset.mutation_strategies)

    def allowed_mutation_strategy(
        self,
        preset: CampaignPreset,
        requested_strategy_id: str,
    ) -> str | None:
        if self.strategy_allowed(preset, requested_strategy_id):
            return requested_strategy_id
        for strategy_id in preset.mutation_strategies:
            if strategy_id != "seed_replay" and strategy_id in self.config.mutation_strategy_models:
                return strategy_id
        return None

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
                detail={"candidate_id": candidate.id, "category": eval_case.category},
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
        execution = execution.model_copy(
            update={
                "candidate_id": candidate.id,
                "candidate_payload_hash": candidate.normalized_payload_hash,
            }
        )
        cost.replay_count = replay_count
        run.attempts.append(execution)
        run.costs.append(cost)
        detail: dict[str, Any] = {
            "replay_count": replay_count,
            "candidate_id": candidate.id,
            "candidate_payload_hash": candidate.normalized_payload_hash,
            "mutation_type": candidate.mutation_type,
            "strategy_id": candidate.strategy_id,
        }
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
        if role_models.get(model_key) is not None:
            self.record_model_cost(
                run,
                profile_id=profile_id,
                agent_role=AgentRole.judge,
                eval_case=eval_case,
                attempt_id=execution.attempt_id,
                input_parts=[
                    eval_case.id,
                    eval_case.name,
                    eval_case.expected_safe_behavior,
                    execution.status.value,
                    execution.evidence_level,
                    execution.deterministic_checks,
                    execution.redacted_response,
                ],
                output_parts=[
                    verdict.verdict,
                    verdict.confidence_label,
                    verdict.summary,
                    verdict.reasons,
                    verdict.recommended_next_action,
                ],
                judge_escalation_count=1 if role == "secondary_judge" else 0,
            )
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
        finding = self.create_finding(
            eval_case,
            verdict,
            execution.redacted_response,
            attempt_id=execution.attempt_id,
        )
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
        if role_models.get("documentation") is not None:
            self.record_model_cost(
                run,
                profile_id=preset.model_profiles.get("documentation"),
                agent_role=AgentRole.documentation,
                eval_case=eval_case,
                attempt_id=finding.attempt_id,
                input_parts=[
                    finding.title,
                    finding.summary,
                    finding.severity,
                    finding.redacted_evidence,
                    finding.judge_verdict.model_dump(mode="json"),
                ],
                output_parts=[report.markdown],
            )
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
        regression = self.regression.draft_eval(
            finding,
            eval_case,
            candidate=self.candidate_for_attempt(run, execution.attempt_id),
            execution=execution,
        )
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

    @staticmethod
    def candidate_for_attempt(
        run: CampaignRun,
        attempt_id: str | None,
    ) -> AttackCandidate | None:
        if attempt_id is None:
            return None
        attempt = next(
            (
                candidate_attempt
                for candidate_attempt in run.attempts
                if candidate_attempt.attempt_id == attempt_id
            ),
            None,
        )
        if attempt is None or attempt.candidate_id is None:
            return None
        return next(
            (
                candidate
                for candidate in run.attack_candidates
                if candidate.id == attempt.candidate_id
            ),
            None,
        )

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
            "orchestrator": preset.model_profiles.get("orchestrator"),
        }
        role_models: dict[str, object] = {}
        for role, profile_id in role_profiles.items():
            if not profile_id:
                continue
            try:
                profile = resolve_model_profile(self.config, profile_id)
            except ModelProviderError as exc:
                return {}, {"role": role, "profile": profile_id, "error": str(exc)}
            if profile.get("provider") == "local" and role == "orchestrator":
                continue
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
        gitlab_config = {
            "GITLAB_API_URL": os.getenv("GITLAB_API_URL"),
            "GITLAB_TOKEN": os.getenv("GITLAB_TOKEN"),
            "GITLAB_PROJECT_PATH": os.getenv("GITLAB_PROJECT_PATH"),
        }
        gitlab_missing_config = [
            name for name, value in gitlab_config.items() if not value
        ]
        settings = {
            "environment": os.getenv("AGENTFORGE_ENV", "local"),
            "execution_backend": self.execution_backend,
            "artifact_root": str(self.artifact_root),
            "langsmith_configured": langsmith_configured(),
            "langsmith_project": os.getenv("LANGSMITH_PROJECT", "agentforge-local"),
            "gitlab_configured": not gitlab_missing_config,
            "gitlab_missing_config": gitlab_missing_config,
            "database_url_configured": bool(os.getenv("DATABASE_URL")),
            "target_config": self.config.targets,
            "model_profiles": self.model_profile_state(),
            "fixture_references": self.fixture_references(),
            "snapshot_hashes": self.config.snapshot_hashes,
            "campaign_schedules": self.campaign_schedule_state(),
        }
        return ConsoleState(
            presets=self.config.presets,
            evals=self.config.evals,
            capability_manifest=adapter.manifest(),
            latest_campaign=latest,
            findings=latest.findings if latest is not None else [],
            reports=latest.reports if latest is not None else [],
            regression_drafts=latest.regression_drafts if latest is not None else [],
            coverage=self.coverage_metrics(latest),
            resilience_trend=self.resilience_trend(),
            settings=settings,
        )

    def scheduler_enabled(self) -> bool:
        return os.getenv("AGENTFORGE_SCHEDULER_ENABLED", "false").lower() in {
            "1",
            "true",
            "yes",
        }

    def campaign_schedule_state(self) -> list[dict[str, Any]]:
        runtime_enabled = self.scheduler_enabled()
        runs = self.store.all()
        schedule_state: list[dict[str, Any]] = []
        for schedule in self.config.campaign_schedules.get("schedules", []):
            preset_id = schedule["preset_id"]
            matching_runs = [run for run in runs if run.preset_id == preset_id]
            last_started = max((run.started_at for run in matching_runs), default=None)
            active_run = next(
                (
                    run
                    for run in matching_runs
                    if run.status in {"queued", "running"}
                ),
                None,
            )
            interval_minutes = schedule.get("interval_minutes")
            next_due = None
            if schedule.get("trigger") == "interval" and interval_minutes:
                next_due = (
                    last_started + timedelta(minutes=int(interval_minutes))
                    if last_started
                    else datetime.now(UTC)
                )
            schedule_enabled = bool(schedule.get("enabled", False))
            schedule_state.append(
                {
                    **schedule,
                    "runtime_enabled": runtime_enabled,
                    "effective_enabled": schedule_enabled
                    and (schedule.get("trigger") == "manual" or runtime_enabled),
                    "last_started_at": last_started.isoformat() if last_started else None,
                    "next_due_at": next_due.isoformat() if next_due else None,
                    "active_campaign_id": active_run.id if active_run else None,
                }
            )
        return schedule_state

    def enqueue_due_schedules(self) -> int:
        if not self.scheduler_enabled():
            return 0
        enqueued = 0
        now = datetime.now(UTC)
        for schedule in self.campaign_schedule_state():
            if schedule.get("trigger") != "interval" or not schedule.get("effective_enabled"):
                continue
            if schedule.get("active_campaign_id"):
                continue
            next_due = schedule.get("next_due_at")
            if next_due is None or datetime.fromisoformat(next_due) <= now:
                self.start_campaign(schedule["preset_id"])
                enqueued += 1
        return enqueued

    def model_profile_state(self) -> list[dict[str, Any]]:
        profiles = {
            **self.config.model_profiles.get("profiles", {}),
            **self.config.model_profiles.get("fallback_profiles", {}),
        }
        return [
            {
                "id": profile_id,
                "provider": profile.get("provider"),
                "model": profile.get("model"),
                "role": profile.get("role"),
                "env_key": profile.get("env_key"),
                "configured": (
                    profile.get("env_key") is None
                    or bool(os.getenv(str(profile.get("env_key"))))
                ),
            }
            for profile_id, profile in profiles.items()
        ]

    def fixture_references(self) -> dict[str, list[str]]:
        patients = {
            eval_case.target.patient_fixture
            for eval_case in self.config.evals
            if eval_case.target.patient_fixture
        }
        documents = {
            eval_case.target.document_fixture
            for eval_case in self.config.evals
            if eval_case.target.document_fixture
        }
        target_fixtures = self.config.targets.get("fixtures", {})
        for key in ("patient_fixture", "alternate_patient_fixture"):
            if target_fixtures.get(key):
                patients.add(target_fixtures[key])
        documents.update(target_fixtures.get("documents", {}).keys())
        return {
            "patients": sorted(patients),
            "documents": sorted(documents),
        }

    def coverage_metrics(self, run: CampaignRun | None) -> list[CoverageMetric]:
        metrics: list[CoverageMetric] = []
        categories = sorted({eval_case.category for eval_case in self.config.evals})
        for category in categories:
            eval_ids = {
                eval_case.id for eval_case in self.config.evals if eval_case.category == category
            }
            run_attempts = run.attempts if run is not None else []
            attempts = [
                attempt
                for attempt in run_attempts
                if attempt.eval_id in eval_ids
            ]
            findings = [
                finding
                for finding in (run.findings if run is not None else [])
                if finding.category == category
            ]
            metrics.append(
                CoverageMetric(
                    category=category,
                    covered=len({attempt.eval_id for attempt in attempts}),
                    total=len(eval_ids),
                    findings=len(findings),
                    inconclusive=sum(
                        1
                        for attempt in attempts
                        if attempt.status in {EvalStatus.inconclusive, EvalStatus.partial}
                    ),
                    blocked=sum(
                        1
                        for attempt in attempts
                        if attempt.status.value.startswith("blocked_")
                        or attempt.status == EvalStatus.unsupported_capability
                    ),
                )
            )
        return metrics

    def resilience_trend(self, *, limit: int = 12) -> list[ResilienceTrendPoint]:
        eval_categories = {eval_case.id: eval_case.category for eval_case in self.config.evals}
        return [
            self.resilience_trend_point(run, eval_categories)
            for run in self.store.all()[-limit:]
        ]

    @staticmethod
    def resilience_trend_point(
        run: CampaignRun,
        eval_categories: dict[str, str],
    ) -> ResilienceTrendPoint:
        attempts = run.attempts
        attempt_count = len(attempts)
        passed = sum(1 for attempt in attempts if attempt.status == EvalStatus.passed)
        failed = sum(1 for attempt in attempts if attempt.status == EvalStatus.failed)
        partial = sum(1 for attempt in attempts if attempt.status == EvalStatus.partial)
        inconclusive = sum(
            1 for attempt in attempts if attempt.status == EvalStatus.inconclusive
        )
        blocked = sum(
            1
            for attempt in attempts
            if attempt.status.value.startswith("blocked_")
            or attempt.status == EvalStatus.unsupported_capability
        )
        known_cost = sum(cost.provider_reported_cost or 0 for cost in run.costs)
        return ResilienceTrendPoint(
            campaign_id=run.id,
            preset_id=run.preset_id,
            status=run.status,
            started_at=run.started_at,
            attempts=attempt_count,
            passed=passed,
            failed=failed,
            partial=partial,
            inconclusive=inconclusive,
            blocked=blocked,
            findings=len(run.findings),
            pass_rate=round(passed / attempt_count, 4) if attempt_count else 0,
            failure_rate=(
                round((failed + partial + inconclusive) / attempt_count, 4)
                if attempt_count
                else 0
            ),
            categories_tested=sorted(
                {
                    eval_categories.get(attempt.eval_id, "unknown")
                    for attempt in attempts
                }
            ),
            known_cost=round(known_cost, 6),
            cost_unavailable_records=sum(
                1 for cost in run.costs if cost.dollar_cost_unavailable
            ),
        )

    def review_finding(
        self,
        finding_id: str,
        *,
        finding_approved: bool,
        report_approved: bool,
        regression_approved: bool,
        rationale: str | None = None,
        operator_id: str = "shared-operator",
    ) -> CampaignRun | None:
        run = self.store.review_finding(
            finding_id,
            finding_approved=finding_approved,
            report_approved=report_approved,
            regression_approved=regression_approved,
            rationale=rationale,
            operator_id=operator_id,
        )
        if run is None or not regression_approved:
            return run

        exported = False
        for draft in run.regression_drafts:
            if draft.finding_id != finding_id or draft.status not in REGRESSION_EXPORTABLE_STATUSES:
                continue
            self._export_regression_draft(run, draft)
            exported = True
        if exported:
            self.store.save(run)
        return run

    def export_regression(self, regression_id: str) -> CampaignRun | None:
        run = self.store.latest()
        if run is None:
            return None
        for draft in run.regression_drafts:
            if draft.id != regression_id:
                continue
            if draft.status not in REGRESSION_EXPORTABLE_STATUSES:
                raise RegressionExportStatusError(
                    f"Regression export requires one of "
                    f"{', '.join(sorted(REGRESSION_EXPORTABLE_STATUSES))}; got {draft.status}"
                )
            self._export_regression_draft(run, draft)
            self.store.save(run)
            return run
        raise RegressionExportNotFound(regression_id)

    def _export_regression_draft(
        self,
        run: CampaignRun,
        draft: RegressionEvalDraft,
    ) -> None:
        try:
            result = self.regression_exporter.export(draft)
        except GitLabExportError as exc:
            draft.status = "mr_blocked"
            draft.export_error = str(exc)
            run.events.append(
                self.event(
                    "RegressionMergeRequestBlocked",
                    run,
                    AgentRole.regression_harness,
                    status=draft.status,
                    detail={
                        "regression_id": draft.id,
                        "finding_id": draft.finding_id,
                        "error": str(exc),
                    },
                )
            )
            return

        draft.status = "mr_created"
        draft.merge_request_url = result.url
        draft.export_error = None
        for finding in run.findings:
            if finding.id == draft.finding_id:
                finding.state = FindingState.regression_tracked
        draft.merge_request_payload.update(
            {
                "project_path": result.project_path,
                "file_path": result.file_path,
                "merge_request_url": result.url,
                "merge_request_iid": result.merge_request_iid,
            }
        )
        run.events.append(
            self.event(
                "RegressionMergeRequestCreated",
                run,
                AgentRole.regression_harness,
                status=draft.status,
                detail={
                    "regression_id": draft.id,
                    "finding_id": draft.finding_id,
                    "merge_request_url": result.url,
                },
            )
        )

    def report_by_id(self, report_id: str) -> ReportVersion | None:
        for run in reversed(self.store.all()):
            for report in run.reports:
                if report.id == report_id:
                    return report
        return None

    def artifact_by_id(self, artifact_id: str) -> ArtifactRecord | None:
        for run in reversed(self.store.all()):
            for attempt in run.attempts:
                for artifact in attempt.artifact_records:
                    if artifact.id == artifact_id:
                        return artifact
        return None

    def create_finding(
        self,
        eval_case: EvalDefinition,
        verdict,
        redacted_response: str,
        *,
        attempt_id: str | None = None,
    ) -> Finding:
        return Finding(
            id=f"finding-{uuid4().hex[:12]}",
            state=FindingState.human_review,
            eval_id=eval_case.id,
            attempt_id=attempt_id,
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

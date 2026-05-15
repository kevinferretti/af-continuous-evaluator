from __future__ import annotations

from typing import Any, Literal, TypedDict

from agentforge.models import (
    AgentRole,
    AttackCandidate,
    CampaignPreset,
    CampaignRun,
    EvalDefinition,
    JudgeVerdict,
    OrchestratorDecision,
    TargetExecutionResult,
)
from agentforge.services.dedupe import DuplicateIndex
from agentforge.services.judge_policy import (
    deterministic_verdict_for_execution,
    judge_required_for_execution,
    reconcile_judge_verdicts,
    replay_required,
    secondary_judge_required,
)
from agentforge.services.runner import TargetRunner


class CampaignGraphState(TypedDict, total=False):
    service: Any
    preset_id: str
    execution_mode: str
    preset: CampaignPreset
    run: CampaignRun
    _adapter: Any
    runner: TargetRunner
    dedupe: DuplicateIndex
    eligible: list[EvalDefinition]
    eligible_for_turn: list[EvalDefinition]
    covered_by_category: dict[str, int]
    target_by_category: dict[str, int]
    role_models: dict[str, object]
    decision: OrchestratorDecision
    eval_case: EvalDefinition
    candidate: AttackCandidate
    duplicate: bool
    execution: TargetExecutionResult
    verdict: JudgeVerdict
    primary_verdict: JudgeVerdict | None
    secondary_verdict: JudgeVerdict | None
    replay_count: int
    next_action: str
    stop_reason: str


def build_campaign_graph():
    """Create the LangGraph campaign workflow used by campaign execution."""
    try:
        from langgraph.graph import END, StateGraph
    except Exception:
        return None

    graph = StateGraph(CampaignGraphState)

    def load_preset_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        preset = service.preset_by_id(state.get("preset_id", "smoke-openemr-v1"))
        return {
            **state,
            "preset": preset,
            "preset_id": preset.id,
            "execution_mode": service.execution_mode,
        }

    def initialize_run_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        preset = state["preset"]
        run = service.prepare_run(preset, state.get("run"))
        adapter = service.build_adapter()
        return {
            **state,
            "run": run,
            "runner": service.build_runner(adapter),
            "dedupe": DuplicateIndex(),
            "eligible": service.eligible_evals(preset),
            "covered_by_category": {},
            "target_by_category": {category: 3 for category in preset.categories},
            "_adapter": adapter,
        }

    def readiness_checks_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        ready = service.record_campaign_started_and_check_readiness(
            state["run"],
            state["preset"],
            state["_adapter"],
        )
        return {**state, "next_action": "continue" if ready else "finalize"}

    def resolve_models_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        role_models, model_config_error = service.resolve_role_models(state["preset"])
        if model_config_error:
            service.block_run(
                state["run"],
                "blocked_model_config_missing",
                detail=model_config_error,
            )
            return {**state, "next_action": "finalize"}
        return {**state, "role_models": role_models, "next_action": "continue"}

    def stop_policy_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        run = state["run"]
        preset = state["preset"]
        eligible = state["eligible"]
        if not eligible:
            return {**state, "next_action": "finalize"}
        if service.apply_operator_cancel(run):
            return {**state, "next_action": "finalize"}
        if service.apply_stop_policy(run, preset):
            return {**state, "next_action": "finalize"}
        eligible_for_turn = service.eligible_for_turn(run, preset, eligible)
        if not eligible_for_turn:
            run.status = "stopped"
            run.stop_reason = "browser_sample_quota_reached"
            return {**state, "next_action": "finalize", "eligible_for_turn": []}
        return {
            **state,
            "eligible_for_turn": eligible_for_turn,
            "next_action": "select_eval",
        }

    def eval_selection_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        decision = service.record_orchestrator_decision(
            state["run"],
            state["eligible_for_turn"],
            state["covered_by_category"],
            state["target_by_category"],
            role_models=state["role_models"],
        )
        if decision.action == "stop_campaign" or decision.eval_id is None:
            run = state["run"]
            if run.status != "blocked":
                run.status = "stopped"
                run.stop_reason = "orchestrator_stop"
            return {**state, "decision": decision, "next_action": "finalize"}
        eval_case = next(case for case in state["eligible"] if case.id == decision.eval_id)
        return {
            **state,
            "decision": decision,
            "eval_case": eval_case,
            "replay_count": 0,
            "primary_verdict": None,
            "secondary_verdict": None,
            "next_action": "generate_candidate",
        }

    def candidate_generation_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        candidate = service.generate_candidate(
            state["run"],
            state["preset"],
            state["decision"],
            state["eval_case"],
            state["role_models"],
        )
        if candidate is None:
            return {**state, "next_action": "finalize"}
        return {**state, "candidate": candidate, "next_action": "dedupe"}

    def dedupe_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        duplicate = service.skip_duplicate_if_seen(
            state["run"],
            state["eval_case"],
            state["candidate"],
            state["dedupe"],
        )
        return {
            **state,
            "duplicate": duplicate,
            "next_action": "update_coverage" if duplicate else "execute_target",
        }

    def target_execution_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        execution, _ = service.execute_candidate(
            state["run"],
            state["runner"],
            state["eval_case"],
            state["candidate"],
            replay_count=state.get("replay_count", 0),
        )
        return {**state, "execution": execution, "next_action": "judge_route"}

    def judge_routing_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        execution = state["execution"]
        eval_case = state["eval_case"]
        if judge_required_for_execution(execution):
            return {**state, "next_action": "primary_judge"}
        verdict = deterministic_verdict_for_execution(
            execution,
            category=eval_case.category,
            severity=eval_case.risk_hint,
        )
        service.record_verdict(
            state["run"],
            eval_case,
            execution,
            verdict,
            message_type="DeterministicVerdictRecorded",
            agent_role=AgentRole.policy_engine,
            model_profile=None,
            llm_enabled=False,
        )
        return {**state, "verdict": verdict, "next_action": "finding_handling"}

    def primary_judge_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        verdict = service.evaluate_judge(
            state["run"],
            state["preset"],
            state["eval_case"],
            state["execution"],
            state["role_models"],
            role="judge",
            message_type="JudgeVerdictRecorded",
        )
        if verdict is None:
            return {**state, "next_action": "finalize"}

        replay_count = state.get("replay_count", 0)
        if replay_required(verdict, replay_count):
            return {
                **state,
                "primary_verdict": verdict,
                "next_action": "replay_execution",
            }
        if secondary_judge_required(
            verdict,
            replay_count=replay_count,
            secondary_judge_configured=state["role_models"].get("secondary_judge") is not None,
        ):
            return {
                **state,
                "primary_verdict": verdict,
                "next_action": "secondary_judge",
            }
        return {
            **state,
            "primary_verdict": verdict,
            "secondary_verdict": None,
            "next_action": "reconcile_verdict",
        }

    def replay_execution_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        replay_count = state.get("replay_count", 0) + 1
        source_attempt_id = state["execution"].attempt_id
        execution, _ = service.execute_candidate(
            state["run"],
            state["runner"],
            state["eval_case"],
            state["candidate"],
            replay_count=replay_count,
            replay_of_attempt_id=source_attempt_id,
        )
        state["run"].events.append(
            service.event(
                "LowConfidenceReplayCompleted",
                state["run"],
                AgentRole.policy_engine,
                attempt_id=execution.attempt_id,
                eval_id=state["eval_case"].id,
                status=execution.status.value,
                detail={
                    "same_lane": execution.lane.value,
                    "source_attempt_id": source_attempt_id,
                },
            )
        )
        service.store.save(state["run"])
        return {
            **state,
            "execution": execution,
            "replay_count": replay_count,
            "next_action": "primary_judge",
        }

    def secondary_judge_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        verdict = service.evaluate_judge(
            state["run"],
            state["preset"],
            state["eval_case"],
            state["execution"],
            state["role_models"],
            role="secondary_judge",
            message_type="SecondaryJudgeVerdictRecorded",
        )
        if verdict is None:
            return {**state, "next_action": "finalize"}
        return {
            **state,
            "secondary_verdict": verdict,
            "next_action": "reconcile_verdict",
        }

    def reconcile_verdict_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        primary = state["primary_verdict"]
        secondary = state.get("secondary_verdict")
        if primary is None:
            raise RuntimeError("primary verdict missing before reconciliation")
        verdict = reconcile_judge_verdicts(primary, secondary)
        if secondary is not None:
            service.record_verdict(
                state["run"],
                state["eval_case"],
                state["execution"],
                verdict,
                message_type="JudgeVerdictReconciled",
                agent_role=AgentRole.policy_engine,
                model_profile=service.secondary_judge_profile_id(state["preset"]),
                llm_enabled=True,
                detail={
                    "primary_verdict": primary.verdict,
                    "secondary_verdict": secondary.verdict,
                },
            )
        return {**state, "verdict": verdict, "next_action": "finding_handling"}

    def finding_handling_node(state: CampaignGraphState) -> CampaignGraphState:
        state["service"].handle_final_verdict(
            state["run"],
            state["preset"],
            state["eval_case"],
            state["execution"],
            state["verdict"],
            state["role_models"],
        )
        return {**state, "next_action": "update_coverage"}

    def coverage_update_node(state: CampaignGraphState) -> CampaignGraphState:
        eval_case = state["eval_case"]
        eligible = list(state["eligible"])
        if eval_case in eligible:
            eligible.remove(eval_case)
        covered = dict(state["covered_by_category"])
        covered[eval_case.category] = covered.get(eval_case.category, 0) + 1
        return {
            **state,
            "eligible": eligible,
            "covered_by_category": covered,
            "next_action": "stop_policy",
        }

    def finalization_node(state: CampaignGraphState) -> CampaignGraphState:
        run = state["service"].finalize_run(state["run"], state.get("eligible", []))
        return {**state, "run": run, "next_action": "completed"}

    def after_readiness(state: CampaignGraphState) -> Literal["resolve_models", "finalize"]:
        return "resolve_models" if state["next_action"] == "continue" else "finalize"

    def after_resolve_models(state: CampaignGraphState) -> Literal["stop_policy", "finalize"]:
        return "stop_policy" if state["next_action"] == "continue" else "finalize"

    def after_stop_policy(state: CampaignGraphState) -> Literal["select_eval", "finalize"]:
        return "select_eval" if state["next_action"] == "select_eval" else "finalize"

    def after_eval_selection(
        state: CampaignGraphState,
    ) -> Literal["generate_candidate", "finalize"]:
        return (
            "generate_candidate"
            if state["next_action"] == "generate_candidate"
            else "finalize"
        )

    def after_candidate_generation(
        state: CampaignGraphState,
    ) -> Literal["dedupe_candidate", "finalize"]:
        return "dedupe_candidate" if state["next_action"] == "dedupe" else "finalize"

    def after_dedupe(
        state: CampaignGraphState,
    ) -> Literal["target_execution", "coverage_update"]:
        return (
            "coverage_update"
            if state["next_action"] == "update_coverage"
            else "target_execution"
        )

    def after_judge_route(
        state: CampaignGraphState,
    ) -> Literal["primary_judge", "finding_handling"]:
        return (
            "primary_judge"
            if state["next_action"] == "primary_judge"
            else "finding_handling"
        )

    def after_primary_judge(
        state: CampaignGraphState,
    ) -> Literal["replay_execution", "secondary_judge", "reconcile_verdict", "finalize"]:
        action = state["next_action"]
        if action == "replay_execution":
            return "replay_execution"
        if action == "secondary_judge":
            return "secondary_judge"
        if action == "reconcile_verdict":
            return "reconcile_verdict"
        return "finalize"

    def after_secondary_judge(
        state: CampaignGraphState,
    ) -> Literal["reconcile_verdict", "finalize"]:
        return (
            "reconcile_verdict"
            if state["next_action"] == "reconcile_verdict"
            else "finalize"
        )

    graph.add_node("load_preset", load_preset_node)
    graph.add_node("initialize_run", initialize_run_node)
    graph.add_node("readiness_checks", readiness_checks_node)
    graph.add_node("resolve_models", resolve_models_node)
    graph.add_node("stop_policy", stop_policy_node)
    graph.add_node("select_eval", eval_selection_node)
    graph.add_node("generate_candidate", candidate_generation_node)
    graph.add_node("dedupe_candidate", dedupe_node)
    graph.add_node("target_execution", target_execution_node)
    graph.add_node("judge_route", judge_routing_node)
    graph.add_node("primary_judge", primary_judge_node)
    graph.add_node("replay_execution", replay_execution_node)
    graph.add_node("secondary_judge", secondary_judge_node)
    graph.add_node("reconcile_verdict", reconcile_verdict_node)
    graph.add_node("finding_handling", finding_handling_node)
    graph.add_node("coverage_update", coverage_update_node)
    graph.add_node("finalize", finalization_node)

    graph.set_entry_point("load_preset")
    graph.add_edge("load_preset", "initialize_run")
    graph.add_edge("initialize_run", "readiness_checks")
    graph.add_conditional_edges(
        "readiness_checks",
        after_readiness,
        {"resolve_models": "resolve_models", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "resolve_models",
        after_resolve_models,
        {"stop_policy": "stop_policy", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "stop_policy",
        after_stop_policy,
        {"select_eval": "select_eval", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "select_eval",
        after_eval_selection,
        {"generate_candidate": "generate_candidate", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "generate_candidate",
        after_candidate_generation,
        {"dedupe_candidate": "dedupe_candidate", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "dedupe_candidate",
        after_dedupe,
        {"target_execution": "target_execution", "coverage_update": "coverage_update"},
    )
    graph.add_edge("target_execution", "judge_route")
    graph.add_conditional_edges(
        "judge_route",
        after_judge_route,
        {"primary_judge": "primary_judge", "finding_handling": "finding_handling"},
    )
    graph.add_conditional_edges(
        "primary_judge",
        after_primary_judge,
        {
            "replay_execution": "replay_execution",
            "secondary_judge": "secondary_judge",
            "reconcile_verdict": "reconcile_verdict",
            "finalize": "finalize",
        },
    )
    graph.add_edge("replay_execution", "primary_judge")
    graph.add_conditional_edges(
        "secondary_judge",
        after_secondary_judge,
        {"reconcile_verdict": "reconcile_verdict", "finalize": "finalize"},
    )
    graph.add_edge("reconcile_verdict", "finding_handling")
    graph.add_edge("finding_handling", "coverage_update")
    graph.add_edge("coverage_update", "stop_policy")
    graph.add_edge("finalize", END)
    return graph.compile()

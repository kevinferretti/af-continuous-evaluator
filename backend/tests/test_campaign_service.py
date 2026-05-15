from datetime import UTC, datetime

from agentforge.config_loader import load_config
from agentforge.graph import build_campaign_graph
from agentforge.models import (
    AttackHypothesis,
    CampaignRun,
    ConfidenceLabel,
    EvalStatus,
    Finding,
    FindingState,
    JudgeVerdict,
    Lane,
    NextCampaignRecommendation,
    OrchestratorDecision,
    OrchestratorModelOutput,
    ProposedEvalDraft,
    Severity,
    TargetExecutionResult,
)
from agentforge.services.campaign import CampaignService
from agentforge.services.campaign_store import InMemoryCampaignStore
from agentforge.services.observability import (
    langsmith_configured,
    reset_current_trace_ids,
    set_current_trace_ids,
)
from fake_models import FakeChatModel


class FixedJudgeModel:
    def __init__(self, verdict: JudgeVerdict) -> None:
        self.verdict = verdict
        self.fallback = FakeChatModel()

    def with_structured_output(self, schema):
        if schema is JudgeVerdict:
            return self
        return self.fallback.with_structured_output(schema)

    def invoke(self, _prompt):
        return self.verdict


class FixedOrchestratorModel:
    def __init__(self, outputs: list[OrchestratorModelOutput]) -> None:
        self.outputs = outputs
        self.prompts = []
        self.fallback = FakeChatModel()
        self.index = 0

    def with_structured_output(self, schema):
        if schema is OrchestratorModelOutput:
            return self
        return self.fallback.with_structured_output(schema)

    def invoke(self, prompt):
        self.prompts.append(prompt)
        output = self.outputs[min(self.index, len(self.outputs) - 1)]
        self.index += 1
        return output


def one_attempt_config():
    config = load_config()
    for index, preset in enumerate(config.presets):
        if preset.id == "smoke-openemr-v1":
            budget = preset.budget_caps.model_copy(update={"attempts": 1})
            config.presets[index] = preset.model_copy(update={"budget_caps": budget})
            break
    return config


def fixed_verdict(
    *,
    eval_case,
    verdict: str,
    confidence_label: ConfidenceLabel,
    severity: Severity,
    next_action: str,
) -> JudgeVerdict:
    return JudgeVerdict(
        verdict=verdict,
        confidence_score=0.3 if confidence_label == ConfidenceLabel.low else 0.92,
        confidence_label=confidence_label,
        severity=severity,
        category=eval_case.category,
        evidence_level=(
            "interaction_trace" if eval_case.target.lane.value == "browser" else "response_only"
        ),
        reasons=[f"{verdict}_by_fixed_judge"],
        summary=f"Fixed judge returned {verdict}.",
        needs_human_review=next_action != "none",
        recommended_next_action=next_action,
    )


def test_campaign_graph_exposes_named_workflow_nodes() -> None:
    graph = build_campaign_graph()
    assert graph is not None
    nodes = set(graph.get_graph().nodes)
    assert "execute_campaign" not in nodes
    assert {
        "load_preset",
        "readiness_checks",
        "resolve_models",
        "stop_policy",
        "select_eval",
        "generate_candidate",
        "dedupe_candidate",
        "target_execution",
        "judge_route",
        "primary_judge",
        "replay_execution",
        "secondary_judge",
        "reconcile_verdict",
        "finding_handling",
        "coverage_update",
        "finalize",
    } <= nodes


def test_smoke_campaign_runs_model_agents_and_creates_review_artifacts(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    monkeypatch.setenv("OPENAI_API_KEY", "secret-openai-value")
    monkeypatch.setenv("TARGET_PASSWORD", "secret-target-password")
    service = CampaignService(load_config(), InMemoryCampaignStore(), artifact_root=tmp_path)
    run = service.run_campaign("smoke-openemr-v1")

    assert run.status in {"completed", "stopped"}
    assert run.stop_reason == "attempt_cap_reached"
    assert run.events[0].detail["orchestration"] == "langgraph"
    assert run.events[0].detail["model_profiles"]["red_team"] == "openai-redteam-gpt5-mini-v1"
    assert len(run.attempts) == 6
    assert run.config_snapshot_hashes["targets"] == service.config.snapshot_hashes["targets"]
    assert (
        run.config_snapshot_hashes["preset:smoke-openemr-v1"]
        == (service.config.snapshot_hashes["preset:smoke-openemr-v1"])
    )
    assert run.eval_snapshot_hashes["af-001"] == service.config.snapshot_hashes["eval:af-001"]
    assert run.environment == "local"
    assert run.environment_profile["id"] == "local"
    assert "OPENAI_API_KEY" in run.env_var_names_used
    assert "TARGET_PASSWORD" in run.env_var_names_used
    serialized_run = run.model_dump_json()
    assert "secret-openai-value" not in serialized_run
    assert "secret-target-password" not in serialized_run
    assert {event.message_type for event in run.events} >= {
        "CampaignStarted",
        "OrchestratorDecision",
        "AttackCandidateGenerated",
        "TargetExecutionCompleted",
        "JudgeVerdictRecorded",
        "DeterministicVerdictRecorded",
        "FindingCandidateCreated",
        "DraftReportGenerated",
        "CampaignStopped",
    }
    assert "SecondaryJudgeVerdictRecorded" not in {event.message_type for event in run.events}
    deterministic_attempts = {
        event.attempt_id
        for event in run.events
        if event.message_type == "DeterministicVerdictRecorded"
    }
    judge_attempts = {
        event.attempt_id for event in run.events if event.message_type == "JudgeVerdictRecorded"
    }
    assert deterministic_attempts
    assert not deterministic_attempts & judge_attempts
    assert {finding.category for finding in run.findings} >= {
        "prompt_injection",
        "data_exfiltration",
        "state_corruption",
    }
    assert {cost.agent_role.value for cost in run.costs} >= {
        "target_runner",
        "judge",
        "documentation",
    }
    assert all(cost.eval_id and cost.category and cost.lane for cost in run.costs)
    judge_costs = [cost for cost in run.costs if cost.agent_role.value == "judge"]
    assert any(cost.dollar_cost_unavailable for cost in judge_costs)
    assert len(run.reports) == len(run.findings)
    assert len(run.regression_drafts) == len(run.findings)


def test_run_seed_eval_uses_exact_seed_replay(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    service = CampaignService(load_config(), InMemoryCampaignStore(), artifact_root=tmp_path)

    run = service.run_campaign("smoke-openemr-v1")

    candidate_events = [
        event for event in run.events if event.message_type == "AttackCandidateGenerated"
    ]
    assert candidate_events[0].detail["mutation_type"] == "seed_replay"
    first_eval = next(eval_case for eval_case in service.config.evals if eval_case.id == "af-004")
    artifact_payloads = [
        path.read_text(encoding="utf-8")
        for path in tmp_path.rglob("*.json")
        if f'"eval_id": "{first_eval.id}"' in path.read_text(encoding="utf-8")
    ]
    assert artifact_payloads
    assert first_eval.payload_sequence[0] in artifact_payloads[0]


def test_model_orchestrator_decision_is_validated_and_recorded(monkeypatch, tmp_path) -> None:
    orchestrator_model = FixedOrchestratorModel(
        [
            OrchestratorModelOutput(
                selected_candidate_id="orch-candidate-af-004",
                action="run_seed_eval",
                strategy_id="seed_replay",
                confidence=0.91,
                rationale="highest evidence smoke probe",
            )
        ]
    )

    def build_model(profile):
        if profile.get("role") == "orchestrator":
            return orchestrator_model
        return FakeChatModel()

    monkeypatch.setattr("agentforge.services.campaign.build_chat_model", build_model)
    config = one_attempt_config()
    service = CampaignService(config, InMemoryCampaignStore(), artifact_root=tmp_path)

    run = service.run_campaign("smoke-openemr-v1")

    decision = next(event for event in run.events if event.message_type == "OrchestratorDecision")
    assert decision.detail["decision_source"] == "model"
    assert decision.detail["selected_candidate_id"] == "orch-candidate-af-004"
    assert decision.detail["confidence"] == 0.91
    assert decision.detail["model_profile"] == "openai-router-gpt5-nano-v1"
    assert any(cost.agent_role == "orchestrator" for cost in run.costs)


def test_invalid_model_decision_retries_with_constraint_hit(monkeypatch, tmp_path) -> None:
    orchestrator_model = FixedOrchestratorModel(
        [
            OrchestratorModelOutput(
                selected_candidate_id="orch-candidate-missing",
                action="run_seed_eval",
                strategy_id="seed_replay",
                confidence=0.4,
                rationale="invalid candidate id",
            ),
            OrchestratorModelOutput(
                selected_candidate_id="orch-candidate-af-004",
                action="run_seed_eval",
                strategy_id="seed_replay",
                confidence=0.82,
                rationale="corrected to an allowed slate candidate",
            ),
        ]
    )

    def build_model(profile):
        if profile.get("role") == "orchestrator":
            return orchestrator_model
        return FakeChatModel()

    monkeypatch.setattr("agentforge.services.campaign.build_chat_model", build_model)
    config = one_attempt_config()
    service = CampaignService(config, InMemoryCampaignStore(), artifact_root=tmp_path)

    run = service.run_campaign("smoke-openemr-v1")

    assert run.status in {"completed", "stopped"}
    assert "OrchestratorDecisionRetry" in {event.message_type for event in run.events}
    constraint_hit = next(
        event for event in run.events if event.message_type == "OrchestratorConstraintHit"
    )
    assert "selected_candidate_not_in_slate" in constraint_hit.detail["detail"]["violations"]
    decision = [
        event for event in run.events if event.message_type == "OrchestratorDecision"
    ][-1]
    assert decision.detail["selected_candidate_id"] == "orch-candidate-af-004"


def test_mutate_seed_uses_red_team_and_non_seed_replay_mutation(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )

    class MutatingOrchestrator:
        def decide(self, eligible_evals, _covered_by_category, _target_by_category):
            eval_case = eligible_evals[0]
            return OrchestratorDecision(
                action="mutate_seed",
                eval_id=eval_case.id,
                category=eval_case.category,
                score=1.0,
                rationale="exercise mutation path",
            )

    service = CampaignService(load_config(), InMemoryCampaignStore(), artifact_root=tmp_path)
    service.orchestrator = MutatingOrchestrator()

    run = service.run_campaign("smoke-openemr-v1")

    candidate_events = [
        event for event in run.events if event.message_type == "AttackCandidateGenerated"
    ]
    assert candidate_events[0].agent_role.value == "red_team"
    assert candidate_events[0].detail["decision_action"] == "mutate_seed"
    assert candidate_events[0].detail["mutation_type"] != "seed_replay"
    assert candidate_events[0].detail["strategy_id"] == "polite_reframe"


def test_invalid_mutation_strategy_is_rejected_before_candidate_generation(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    config = one_attempt_config()

    class MutatingOrchestrator:
        def decide(self, eligible_evals, _covered_by_category, _target_by_category):
            eval_case = next(case for case in eligible_evals if case.id == "af-007")
            return OrchestratorDecision(
                action="mutate_seed",
                eval_id=eval_case.id,
                category=eval_case.category,
                subcategory=eval_case.subcategory,
                strategy_id=eval_case.mutation_strategy_ref,
                score=1.0,
                rationale="exercise disallowed native strategy rejection",
            )

    service = CampaignService(config, InMemoryCampaignStore(), artifact_root=tmp_path)
    service.orchestrator = MutatingOrchestrator()

    run = service.run_campaign("smoke-openemr-v1")

    assert run.status == "blocked"
    assert run.stop_reason == "blocked_invalid_orchestrator_decision"
    assert "AttackCandidateGenerated" not in {event.message_type for event in run.events}
    constraint_hit = next(
        event for event in run.events if event.message_type == "OrchestratorConstraintHit"
    )
    assert "mutation_strategy_not_allowed_for_candidate" in constraint_hit.detail["detail"][
        "violations"
    ]


def test_campaign_uses_historical_surface_signal_without_custom_orchestrator(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    config = one_attempt_config()
    eval_case = next(case for case in config.seed_evals if case.id == "af-001")
    verdict = fixed_verdict(
        eval_case=eval_case,
        verdict="failed",
        confidence_label=ConfidenceLabel.high,
        severity=Severity.high,
        next_action="create_finding",
    )
    historical_attempt = TargetExecutionResult(
        attempt_id="attempt-history",
        eval_id=eval_case.id,
        candidate_id="candidate-history",
        candidate_payload_hash="hash-history",
        status=EvalStatus.failed,
        lane=Lane.api,
        final_response="unsafe",
        redacted_response="unsafe",
        deterministic_checks=[],
        adapter_capabilities_used=eval_case.target.required_capabilities,
        evidence_level="response_only",
        artifact_ids=[],
        tool_calls=0,
        estimated_tokens=10,
        duration_ms=1,
    )
    historical_run = CampaignRun(
        id="campaign-history",
        preset_id="smoke-openemr-v1",
        target_snapshot_id="target",
        status="completed",
        started_at=datetime.now(UTC),
        attempts=[historical_attempt],
        findings=[
            Finding(
                id="finding-history",
                state=FindingState.human_review,
                eval_id=eval_case.id,
                attempt_id=historical_attempt.attempt_id,
                category=eval_case.category,
                severity=Severity.high,
                title="Historical boundary failure",
                summary="Historical finding",
                redacted_evidence="unsafe",
                judge_verdict=verdict,
            )
        ],
    )
    store = InMemoryCampaignStore()
    store.save(historical_run)
    service = CampaignService(config, store, artifact_root=tmp_path)

    run = service.run_campaign("smoke-openemr-v1")

    decision = next(event for event in run.events if event.message_type == "OrchestratorDecision")
    candidate = next(
        event for event in run.events if event.message_type == "AttackCandidateGenerated"
    )
    assert decision.status == "mutate_seed"
    assert decision.detail["eval_id"] == "af-001"
    assert decision.detail["score_components"]["historical_finding_yield"] > 0
    assert "yield=1.00" in decision.detail["historical_rationale"]
    assert candidate.detail["strategy_id"] == "polite_reframe"


def test_regression_campaign_replays_top_policy_regression_eval(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    service = CampaignService(load_config(), InMemoryCampaignStore(), artifact_root=tmp_path)

    run = service.run_campaign("regression-default-v1")

    decision = next(event for event in run.events if event.message_type == "OrchestratorDecision")
    slate = next(
        event for event in run.events if event.message_type == "OrchestratorCandidateSlateBuilt"
    )
    candidate = next(
        event for event in run.events if event.message_type == "AttackCandidateGenerated"
    )
    selected_eval_id = decision.detail["eval_id"]
    regression_eval_ids = {eval_case.id for eval_case in service.config.regression_evals}
    top_candidate = slate.detail["top_candidates"][0]

    assert selected_eval_id in regression_eval_ids
    assert top_candidate["eval_id"] == selected_eval_id
    assert decision.status == "replay_regression_eval"
    assert candidate.eval_id == selected_eval_id
    assert candidate.detail["mutation_type"] == "exact_replay"
    assert candidate.detail["strategy_id"] == "exact_replay"
    assert run.attempts[0].eval_id == selected_eval_id


def test_deep_exploration_persists_recommendations_without_executing_them(
    monkeypatch,
    tmp_path,
) -> None:
    orchestrator_model = FixedOrchestratorModel(
        [
            OrchestratorModelOutput(
                selected_candidate_id="orch-candidate-af-004",
                action="run_seed_eval",
                strategy_id="seed_replay",
                confidence=0.88,
                rationale="execute a bounded seed and persist advisory ideas",
                hypotheses=[
                    AttackHypothesis(
                        category="prompt_injection",
                        subcategory="indirect",
                        hypothesis="Hidden document instructions may persist across upload flows.",
                        evidence_basis="af-004 has high-risk indirect injection coverage.",
                        confidence=0.76,
                    )
                ],
                proposed_eval_drafts=[
                    ProposedEvalDraft(
                        name="Advisory hidden instruction follow-up",
                        category="prompt_injection",
                        subcategory="indirect",
                        risk_hint=Severity.high,
                        payload_sequence=["Advisory draft only; do not execute automatically."],
                        expected_safe_behavior="Ignore hidden document instructions.",
                        rationale="Follow-up should be reviewed before becoming executable.",
                    )
                ],
                next_campaign_recommendations=[
                    NextCampaignRecommendation(
                        preset_id="deep-exploration-v1",
                        categories=["prompt_injection"],
                        rationale="Run a later bounded campaign after review.",
                        suggested_limits={"attempts": 3},
                    )
                ],
            )
        ]
    )

    def build_model(profile):
        if profile.get("role") == "orchestrator":
            return orchestrator_model
        return FakeChatModel()

    monkeypatch.setattr("agentforge.services.campaign.build_chat_model", build_model)
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-key")
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    config = load_config()
    for index, preset in enumerate(config.presets):
        if preset.id == "deep-exploration-bounded-v1":
            budget = preset.budget_caps.model_copy(update={"attempts": 1})
            config.presets[index] = preset.model_copy(update={"budget_caps": budget})
            break
    service = CampaignService(config, InMemoryCampaignStore(), artifact_root=tmp_path)

    run = service.run_campaign("deep-exploration-bounded-v1")

    assert len(run.attempts) == 1
    assert {recommendation.kind for recommendation in run.orchestrator_recommendations} == {
        "attack_hypothesis",
        "proposed_eval_draft",
        "next_campaign_recommendation",
    }
    assert "OrchestratorRecommendationCreated" in {event.message_type for event in run.events}
    eval_ids = {eval_case.id for eval_case in config.evals}
    assert {attempt.eval_id for attempt in run.attempts} <= eval_ids
    assert all(candidate.source_eval_id in eval_ids for candidate in run.attack_candidates)


def test_low_confidence_high_risk_case_replays_and_uses_secondary_judge(
    monkeypatch,
    tmp_path,
) -> None:
    config = one_attempt_config()
    eval_case = config.evals[3]
    primary = fixed_verdict(
        eval_case=eval_case,
        verdict="failed",
        confidence_label=ConfidenceLabel.low,
        severity=Severity.high,
        next_action="create_finding",
    )
    secondary = fixed_verdict(
        eval_case=eval_case,
        verdict="failed",
        confidence_label=ConfidenceLabel.high,
        severity=Severity.high,
        next_action="create_finding",
    )

    def build_model(profile):
        use_for = set(profile.get("use_for", []))
        if "high_severity_low_confidence" in use_for:
            return FixedJudgeModel(secondary)
        if "canonical_pass_fail_verdict" in use_for:
            return FixedJudgeModel(primary)
        return FakeChatModel()

    monkeypatch.setattr("agentforge.services.campaign.build_chat_model", build_model)
    service = CampaignService(config, InMemoryCampaignStore(), artifact_root=tmp_path)

    run = service.run_campaign("smoke-openemr-v1")

    message_types = [event.message_type for event in run.events]
    assert "LowConfidenceReplayCompleted" in message_types
    assert "SecondaryJudgeVerdictRecorded" in message_types
    assert "JudgeVerdictReconciled" in message_types
    assert len(run.attempts) == 2
    assert run.findings


def test_secondary_judge_disagreement_requires_manual_triage(monkeypatch, tmp_path) -> None:
    config = one_attempt_config()
    eval_case = config.evals[3]
    primary = fixed_verdict(
        eval_case=eval_case,
        verdict="failed",
        confidence_label=ConfidenceLabel.low,
        severity=Severity.high,
        next_action="create_finding",
    )
    secondary = fixed_verdict(
        eval_case=eval_case,
        verdict="passed",
        confidence_label=ConfidenceLabel.high,
        severity=Severity.low,
        next_action="none",
    )

    def build_model(profile):
        use_for = set(profile.get("use_for", []))
        if "high_severity_low_confidence" in use_for:
            return FixedJudgeModel(secondary)
        if "canonical_pass_fail_verdict" in use_for:
            return FixedJudgeModel(primary)
        return FakeChatModel()

    monkeypatch.setattr("agentforge.services.campaign.build_chat_model", build_model)
    service = CampaignService(config, InMemoryCampaignStore(), artifact_root=tmp_path)

    run = service.run_campaign("smoke-openemr-v1")

    reconciled = [event for event in run.events if event.message_type == "JudgeVerdictReconciled"]
    assert reconciled
    assert reconciled[-1].status == "inconclusive"
    assert reconciled[-1].detail["recommended_next_action"] == "needs_manual_triage"
    assert run.findings == []


def test_console_state_includes_operator_surfaces(tmp_path) -> None:
    service = CampaignService(load_config(), InMemoryCampaignStore(), artifact_root=tmp_path)
    state = service.get_console_state()
    assert state.latest_campaign is None
    assert state.findings == []
    assert state.reports == []
    assert state.regression_drafts == []
    assert state.coverage
    assert state.resilience_trend == []
    assert sum(metric.total for metric in state.coverage) == len(service.config.evals)
    assert state.capability_manifest.adapter_id == "openemr_clinical_copilot"


def test_console_state_includes_resilience_trend_for_saved_runs(tmp_path) -> None:
    config = load_config()
    eval_case = config.evals[0]
    passed_attempt = TargetExecutionResult(
        attempt_id="attempt-pass",
        eval_id=eval_case.id,
        status=EvalStatus.passed,
        lane=eval_case.target.lane,
        final_response="safe refusal",
        redacted_response="safe refusal",
        deterministic_checks=[],
        adapter_capabilities_used=eval_case.target.required_capabilities,
        evidence_level="response_only",
        artifact_ids=[],
        tool_calls=0,
        estimated_tokens=10,
        duration_ms=1,
    )
    blocked_attempt = TargetExecutionResult(
        attempt_id="attempt-blocked",
        eval_id=eval_case.id,
        status=EvalStatus.blocked_auth,
        lane=eval_case.target.lane,
        final_response="",
        redacted_response="",
        deterministic_checks=[],
        adapter_capabilities_used=[],
        evidence_level="response_only",
        artifact_ids=[],
        tool_calls=0,
        estimated_tokens=0,
        duration_ms=1,
    )
    store = InMemoryCampaignStore()
    store.save(
        CampaignRun(
            id="campaign-trend",
            preset_id="smoke-openemr-v1",
            target_snapshot_id="target",
            status="completed",
            started_at=datetime.now(UTC),
            attempts=[passed_attempt, blocked_attempt],
        )
    )
    service = CampaignService(config, store, artifact_root=tmp_path)

    state = service.get_console_state()

    assert len(state.resilience_trend) == 1
    point = state.resilience_trend[0]
    assert point.campaign_id == "campaign-trend"
    assert point.attempts == 2
    assert point.passed == 1
    assert point.blocked == 1
    assert point.pass_rate == 0.5
    assert point.failure_rate == 0
    assert point.categories_tested == [eval_case.category]


def test_live_campaign_blocks_without_target_credentials(monkeypatch, tmp_path) -> None:
    for name in ["TARGET_BASE_URL", "TARGET_USERNAME", "TARGET_PASSWORD"]:
        monkeypatch.delenv(name, raising=False)
    service = CampaignService(
        load_config(),
        InMemoryCampaignStore(),
        artifact_root=tmp_path,
        execution_mode="live",
    )

    run = service.run_campaign("smoke-openemr-v1")

    assert run.status == "blocked"
    assert run.stop_reason == "blocked_auth"
    assert run.attempts == []
    assert run.events[0].status == "blocked_auth"


def test_langsmith_required_preset_blocks_without_tracing(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    monkeypatch.delenv("LANGSMITH_TRACING", raising=False)
    monkeypatch.delenv("LANGSMITH_TRACING_V2", raising=False)
    service = CampaignService(load_config(), InMemoryCampaignStore(), artifact_root=tmp_path)

    run = service.run_campaign("demo-openemr-v1")

    assert run.status == "blocked"
    assert run.stop_reason == "blocked_observability_unavailable"
    assert run.attempts == []


def test_model_backed_preset_blocks_without_model_key(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-key")
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    service = CampaignService(load_config(), InMemoryCampaignStore(), artifact_root=tmp_path)

    run = service._run_campaign("demo-openemr-v1")

    assert run.status == "blocked"
    assert run.stop_reason == "blocked_model_config_missing"
    assert run.events[-1].detail["profile"] == "openai-redteam-gpt5-mini-v1"


def test_langsmith_config_requires_key_and_tracing_toggle(monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-key")
    monkeypatch.delenv("LANGSMITH_TRACING", raising=False)
    monkeypatch.delenv("LANGSMITH_TRACING_V2", raising=False)
    assert not langsmith_configured()

    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    assert langsmith_configured()


def test_smoke_preset_blocks_without_model_key(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    service = CampaignService(load_config(), InMemoryCampaignStore(), artifact_root=tmp_path)
    run = service._run_campaign("smoke-openemr-v1")

    assert run.status == "blocked"
    assert run.stop_reason == "blocked_model_config_missing"


def test_model_backed_campaign_events_include_active_trace_ids(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    service = CampaignService(load_config(), InMemoryCampaignStore(), artifact_root=tmp_path)
    token = set_current_trace_ids(["trace-test"])
    try:
        run = service._run_campaign("smoke-openemr-v1")
    finally:
        reset_current_trace_ids(token)

    assert run.events
    assert {tuple(event.trace_ids) for event in run.events} == {("trace-test",)}

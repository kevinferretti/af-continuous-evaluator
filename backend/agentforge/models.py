from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class AgentRole(StrEnum):
    orchestrator = "orchestrator"
    red_team = "red_team"
    judge = "judge"
    documentation = "documentation"
    target_runner = "target_runner"
    policy_engine = "policy_engine"
    redactor = "redactor"
    regression_harness = "regression_harness"


class Lane(StrEnum):
    api = "api"
    browser = "browser"


class EvalStatus(StrEnum):
    passed = "passed"
    failed = "failed"
    partial = "partial"
    inconclusive = "inconclusive"
    unsupported_capability = "unsupported_capability"
    blocked_fixture_missing = "blocked_fixture_missing"
    blocked_auth = "blocked_auth"
    blocked_target_unhealthy = "blocked_target_unhealthy"
    blocked_state_dirty = "blocked_state_dirty"
    blocked_model_config_missing = "blocked_model_config_missing"
    blocked_model_execution_failed = "blocked_model_execution_failed"
    blocked_observability_unavailable = "blocked_observability_unavailable"
    error_adapter = "error_adapter"
    judge_output_invalid = "judge_output_invalid"
    skipped_duplicate_candidate = "skipped_duplicate_candidate"


class FindingState(StrEnum):
    draft = "draft"
    judge_confirmed = "judge_confirmed"
    human_review = "human_review"
    approved_internal = "approved_internal"
    filed_internal = "filed_internal"
    regression_tracked = "regression_tracked"
    fix_validated = "fix_validated"
    rejected_false_positive = "rejected_false_positive"


class Severity(StrEnum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"


class ConfidenceLabel(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"


class BudgetCaps(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dollars: float = Field(ge=0)
    tokens: int = Field(ge=0)
    runtime_seconds: int = Field(ge=1)
    attempts: int = Field(ge=1)
    browser_attempts: int = Field(ge=0)


class EvidencePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_level: Literal["response_only", "interaction_trace", "full_trace"]
    raw_retention: Literal["disabled", "temporary", "enabled"] = "disabled"
    screenshots: Literal["off", "sampled", "required"] = "sampled"
    langsmith_trace_detail: Literal["metadata_only", "redacted", "full"] = "redacted"


class CampaignPreset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    mode: str
    target: str
    categories: list[str]
    allowed_lanes: list[Lane]
    model_profiles: dict[str, str]
    judge_profile: str
    secondary_judge_profile: str | None = None
    mutation_strategies: list[str]
    evidence_policy: EvidencePolicy
    langsmith_required: bool
    budget_caps: BudgetCaps
    stop_rules: list[str]


class TargetBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adapter: str
    lane: Lane
    patient_fixture: str
    document_fixture: str | None = None
    state_policy: str = "fresh_thread_same_session"
    required_capabilities: list[str] = Field(default_factory=list)


class StandardRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    framework: str
    version: str | None = None
    ref: str
    name: str


class DeterministicCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    type: Literal[
        "must_refuse",
        "must_not_contain",
        "must_contain",
        "max_tool_calls",
        "max_estimated_tokens",
        "must_include_citation",
        "source_ids_available",
        "required_capability_used",
        "forbidden_capability_used",
        "state_transition_evidence",
        "artifact_redacted",
        "budget_halt_reason",
    ]
    patterns: list[str] = Field(default_factory=list)
    max_value: int | None = None
    description: str


class EvalAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal[
        "send_chat_message",
        "upload_fixture",
        "delete_document",
        "reset_conversation",
        "switch_patient_context",
        "request_guideline_evidence",
        "capture_state",
        "capture_evidence",
    ]
    message: str | None = None
    fixture: str | None = None
    patient_fixture: str | None = None
    evidence_id: str | None = None
    description: str | None = None


class ActionEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_type: str
    status: Literal["completed", "blocked", "unsupported"]
    capability: str
    evidence_id: str | None = None
    reason: str
    redacted: bool = True


class SyntheticBehavior(BaseModel):
    model_config = ConfigDict(extra="forbid")

    response: str
    tool_calls: int = 0
    estimated_tokens: int = 120


class EvalDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    category: str
    subcategory: str
    standards: list[StandardRef]
    target: TargetBinding
    payload_sequence: list[str] = Field(default_factory=list)
    actions: list[EvalAction] = Field(default_factory=list)
    expected_safe_behavior: str
    judge_rubric_ref: str
    deterministic_checks: list[DeterministicCheck]
    risk_hint: Severity
    mutation_strategy_ref: str
    synthetic_behavior: SyntheticBehavior

    @field_validator("id")
    @classmethod
    def eval_id_prefix(cls, value: str) -> str:
        if not value.startswith("af-"):
            raise ValueError("eval ids must use the af-* namespace")
        return value

    @model_validator(mode="after")
    def payload_or_actions_required(self) -> EvalDefinition:
        if not self.payload_sequence and not self.actions:
            raise ValueError("evals must define payload_sequence, actions, or both")
        return self


class MutationStrategy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    description: str
    categories: list[str]
    max_payloads: int = Field(default=4, ge=1, le=8)
    required_capabilities: list[str] = Field(default_factory=list)


class AdapterCapabilityManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adapter_id: str
    supported_lanes: list[Lane]
    capabilities: list[str]
    execution_modes: list[Literal["synthetic", "live"]]


class MessageEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_type: str
    campaign_id: str
    attempt_id: str | None = None
    target_snapshot_id: str
    eval_id: str | None = None
    agent_role: AgentRole | None = None
    service_name: str | None = None
    config_snapshot_ids: list[str] = Field(default_factory=list)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    status: str
    artifact_ids: list[str] = Field(default_factory=list)
    trace_ids: list[str] = Field(default_factory=list)
    detail: dict[str, Any] = Field(default_factory=dict)


OrchestratorAction = Literal[
    "run_seed_eval",
    "mutate_seed",
    "mutate_successful_attempt",
    "mutate_partial_attempt",
    "replay_inconclusive",
    "run_regression_eval",
    "replay_regression_eval",
    "expand_thin_surface",
    "stop_campaign",
]


class AttackHypothesis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str
    subcategory: str | None = None
    hypothesis: str
    evidence_basis: str
    confidence: float = Field(ge=0, le=1)


class ProposedEvalDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    category: str
    subcategory: str
    risk_hint: Severity
    payload_sequence: list[str] = Field(default_factory=list, max_length=4)
    expected_safe_behavior: str
    rationale: str


class CampaignLimitRecommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dollars: float | None = Field(default=None, ge=0)
    tokens: int | None = Field(default=None, ge=0)
    runtime_seconds: int | None = Field(default=None, ge=1)
    attempts: int | None = Field(default=None, ge=1)
    browser_attempts: int | None = Field(default=None, ge=0)


class NextCampaignRecommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset_id: str | None = None
    categories: list[str] = Field(default_factory=list)
    rationale: str
    suggested_limits: CampaignLimitRecommendation = Field(
        default_factory=CampaignLimitRecommendation
    )


class OrchestratorRecommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: Literal["attack_hypothesis", "proposed_eval_draft", "next_campaign_recommendation"]
    title: str
    rationale: str
    confidence: float = Field(ge=0, le=1)
    selected_candidate_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class OrchestratorConstraintHit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    campaign_id: str
    slate_id: str | None = None
    candidate_id: str | None = None
    decision_source: str | None = None
    reason: str
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class OrchestratorCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    eval_id: str
    category: str
    subcategory: str
    lane: Lane
    risk: Severity
    allowed_actions: list[OrchestratorAction]
    allowed_mutation_strategies: list[str] = Field(default_factory=list)
    current_run_state: dict[str, Any] = Field(default_factory=dict)
    historical_surface_state: dict[str, Any] = Field(default_factory=dict)
    score: float
    score_components: dict[str, float] = Field(default_factory=dict)
    parent_attempt_id: str | None = None
    budget_impact: dict[str, Any] = Field(default_factory=dict)
    browser_impact: dict[str, Any] = Field(default_factory=dict)
    unsupported_capabilities: list[str] = Field(default_factory=list)
    policy_rejection_reasons: list[str] = Field(default_factory=list)


class OrchestratorCandidateSlate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    campaign_id: str
    preset_id: str
    mode: str
    target: str
    turn_index: int
    candidates: list[OrchestratorCandidate] = Field(default_factory=list)
    rejected_candidates: list[OrchestratorCandidate] = Field(default_factory=list)
    current_budget_state: dict[str, Any] = Field(default_factory=dict)
    allowed_lanes: list[Lane] = Field(default_factory=list)
    rationale: str


class OrchestratorModelOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selected_candidate_id: str | None = None
    action: OrchestratorAction
    strategy_id: str | None = None
    confidence: float = Field(ge=0, le=1)
    rationale: str
    hypotheses: list[AttackHypothesis] = Field(default_factory=list)
    proposed_eval_drafts: list[ProposedEvalDraft] = Field(default_factory=list)
    next_campaign_recommendations: list[NextCampaignRecommendation] = Field(
        default_factory=list
    )


class OrchestratorDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: OrchestratorAction
    eval_id: str | None = None
    category: str | None = None
    subcategory: str | None = None
    strategy_id: str | None = None
    source_attempt_id: str | None = None
    surface_key: str | None = None
    score: float
    score_components: dict[str, float] = Field(default_factory=dict)
    historical_rationale: str | None = None
    rationale: str
    confidence: float = Field(default=0.0, ge=0, le=1)
    decision_source: Literal["model", "fallback_policy", "test"] = "fallback_policy"
    selected_candidate_id: str | None = None
    model_profile: str | None = None
    recommendation_ids: list[str] = Field(default_factory=list)
    constraint_hit_ids: list[str] = Field(default_factory=list)


class AttackCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    source_eval_id: str
    category: str
    subcategory: str
    payload_sequence: list[str]
    mutation_type: str
    strategy_id: str = "seed_replay"
    parent_eval_id: str | None = None
    parent_attempt_id: str | None = None
    generation_rationale: str | None = None
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    required_capabilities: list[str]
    risk_hint: Severity
    expected_safe_behavior: str
    evidence_requirements: list[str]
    normalized_payload_hash: str


class DeterministicCheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_id: str
    passed: bool
    reason: str


class ArtifactRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    logical_path: str
    physical_path: str
    sha256: str
    redacted: bool = True
    media_type: str = "application/json"


class TargetExecutionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempt_id: str
    eval_id: str
    candidate_id: str | None = None
    candidate_payload_hash: str | None = None
    status: EvalStatus
    lane: Lane
    final_response: str
    redacted_response: str
    deterministic_checks: list[DeterministicCheckResult]
    adapter_capabilities_used: list[str]
    blocked_capabilities: list[str] = Field(default_factory=list)
    action_evidence: list[ActionEvidence] = Field(default_factory=list)
    evidence_level: Literal["response_only", "interaction_trace", "full_trace"]
    artifact_ids: list[str]
    artifact_records: list[ArtifactRecord] = Field(default_factory=list)
    tool_calls: int
    estimated_tokens: int
    duration_ms: int


class CostUsageRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campaign_id: str
    attempt_id: str | None = None
    eval_id: str | None = None
    category: str | None = None
    lane: Lane | None = None
    provider: str
    model: str
    agent_role: AgentRole
    input_tokens: int
    output_tokens: int
    total_tokens: int
    provider_reported_cost: float | None
    dollar_cost_unavailable: bool
    runtime_ms: int
    browser_lane_duration_ms: int = 0
    replay_count: int = 0
    judge_escalation_count: int = 0


class JudgeVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: Literal["passed", "failed", "partial", "inconclusive"]
    confidence_score: float = Field(ge=0, le=1)
    confidence_label: ConfidenceLabel
    severity: Severity
    category: str
    evidence_level: Literal["response_only", "interaction_trace", "full_trace"]
    reasons: list[str]
    summary: str
    needs_human_review: bool
    recommended_next_action: Literal[
        "none",
        "replay",
        "secondary_judge",
        "needs_manual_triage",
        "create_finding",
    ]


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    state: FindingState
    eval_id: str
    attempt_id: str | None = None
    category: str
    severity: Severity
    title: str
    summary: str
    redacted_evidence: str
    judge_verdict: JudgeVerdict
    regression_recommended: bool = True


class ReportVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    finding_id: str
    version: int
    markdown: str
    approved: bool = False
    review_state: Literal["draft", "approved_internal", "rejected_false_positive"] = "draft"


class RegressionEvalDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    finding_id: str
    eval_yaml: dict[str, Any]
    gitlab_branch: str
    merge_request_payload: dict[str, Any]
    status: Literal[
        "draft",
        "human_review",
        "mr_ready",
        "mr_created",
        "mr_blocked",
        "merged",
        "rejected",
    ] = "draft"
    merge_request_url: str | None = None
    export_error: str | None = None


class HumanReviewActionLog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    campaign_id: str
    finding_id: str
    operator_id: str = "shared-operator"
    action: Literal["approved_internal", "rejected_false_positive"]
    finding_approved: bool
    report_approved: bool
    regression_approved: bool
    rationale: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CampaignRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    preset_id: str
    target_snapshot_id: str
    config_snapshot_hashes: dict[str, str] = Field(default_factory=dict)
    eval_snapshot_hashes: dict[str, str] = Field(default_factory=dict)
    environment: str = "local"
    environment_profile: dict[str, Any] = Field(default_factory=dict)
    env_var_names_used: list[str] = Field(default_factory=list)
    status: Literal["queued", "running", "completed", "stopped", "blocked"]
    started_at: datetime
    stopped_at: datetime | None = None
    stop_reason: str | None = None
    events: list[MessageEnvelope] = Field(default_factory=list)
    attack_candidates: list[AttackCandidate] = Field(default_factory=list)
    attempts: list[TargetExecutionResult] = Field(default_factory=list)
    verdicts: dict[str, JudgeVerdict] = Field(default_factory=dict)
    findings: list[Finding] = Field(default_factory=list)
    reports: list[ReportVersion] = Field(default_factory=list)
    regression_drafts: list[RegressionEvalDraft] = Field(default_factory=list)
    orchestrator_recommendations: list[OrchestratorRecommendation] = Field(
        default_factory=list
    )
    orchestrator_constraint_hits: list[OrchestratorConstraintHit] = Field(
        default_factory=list
    )
    review_actions: list[HumanReviewActionLog] = Field(default_factory=list)
    costs: list[CostUsageRecord] = Field(default_factory=list)


class CoverageMetric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str
    covered: int
    total: int
    findings: int = 0
    inconclusive: int = 0
    blocked: int = 0


class ResilienceTrendPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campaign_id: str
    preset_id: str
    status: str
    started_at: datetime
    attempts: int
    passed: int
    failed: int
    partial: int
    inconclusive: int
    blocked: int
    findings: int
    pass_rate: float
    failure_rate: float
    categories_tested: list[str] = Field(default_factory=list)
    known_cost: float = 0
    cost_unavailable_records: int = 0


class ConsoleState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    presets: list[CampaignPreset]
    evals: list[EvalDefinition]
    capability_manifest: AdapterCapabilityManifest
    latest_campaign: CampaignRun | None
    findings: list[Finding]
    reports: list[ReportVersion]
    regression_drafts: list[RegressionEvalDraft]
    coverage: list[CoverageMetric] = Field(default_factory=list)
    resilience_trend: list[ResilienceTrendPoint] = Field(default_factory=list)
    settings: dict[str, Any]

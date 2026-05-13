from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from agentforge.db.base import Base

JsonType = JSON().with_variant(JSONB, "postgresql")


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class Target(Base, TimestampMixin):
    __tablename__ = "targets"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    adapter_id: Mapped[str] = mapped_column(String(120), nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    config: Mapped[dict] = mapped_column(JsonType, nullable=False)


class TargetSnapshot(Base, TimestampMixin):
    __tablename__ = "target_snapshots"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    target_id: Mapped[str] = mapped_column(ForeignKey("targets.id"), nullable=False)
    hash: Mapped[str] = mapped_column(String(64), nullable=False)
    rendered_config: Mapped[dict] = mapped_column(JsonType, nullable=False)


class CampaignPresetRecord(Base, TimestampMixin):
    __tablename__ = "campaign_presets"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    hash: Mapped[str] = mapped_column(String(64), nullable=False)
    preset: Mapped[dict] = mapped_column(JsonType, nullable=False)


class CampaignRunRecord(Base, TimestampMixin):
    __tablename__ = "campaign_runs"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    preset_id: Mapped[str] = mapped_column(String(120), nullable=False)
    target_snapshot_id: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(80), nullable=False)
    stop_reason: Mapped[str | None] = mapped_column(String(120))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    config_snapshot_hashes: Mapped[dict | None] = mapped_column(JsonType)
    eval_snapshot_hashes: Mapped[dict | None] = mapped_column(JsonType)
    run_state: Mapped[dict | None] = mapped_column(JsonType)


class CampaignEvent(Base):
    __tablename__ = "campaign_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaign_runs.id"), nullable=False)
    attempt_id: Mapped[str | None] = mapped_column(String(120))
    eval_id: Mapped[str | None] = mapped_column(String(120))
    message_type: Mapped[str] = mapped_column(String(120), nullable=False)
    agent_role: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(120), nullable=False)
    detail: Mapped[dict] = mapped_column(JsonType, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EvalDefinitionRecord(Base, TimestampMixin):
    __tablename__ = "eval_definitions"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    category: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    subcategory: Mapped[str] = mapped_column(String(120), nullable=False)
    definition: Mapped[dict] = mapped_column(JsonType, nullable=False)


class EvalSnapshot(Base, TimestampMixin):
    __tablename__ = "eval_snapshots"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    eval_id: Mapped[str] = mapped_column(ForeignKey("eval_definitions.id"), nullable=False)
    hash: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot: Mapped[dict] = mapped_column(JsonType, nullable=False)


class SeedAttack(Base, TimestampMixin):
    __tablename__ = "seed_attacks"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    eval_id: Mapped[str] = mapped_column(ForeignKey("eval_definitions.id"), nullable=False)
    category: Mapped[str] = mapped_column(String(120), nullable=False)
    payload_sequence: Mapped[list] = mapped_column(JsonType, nullable=False)


class Attempt(Base, TimestampMixin):
    __tablename__ = "attempts"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaign_runs.id"), nullable=False)
    eval_id: Mapped[str] = mapped_column(String(120), nullable=False)
    lane: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(120), nullable=False)
    evidence_packet: Mapped[dict] = mapped_column(JsonType, nullable=False)


class AttackCandidateRecord(Base, TimestampMixin):
    __tablename__ = "attack_candidates"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    attempt_id: Mapped[str | None] = mapped_column(ForeignKey("attempts.id"))
    source_eval_id: Mapped[str] = mapped_column(String(120), nullable=False)
    normalized_payload_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    candidate: Mapped[dict] = mapped_column(JsonType, nullable=False)


class JudgeVerdictRecord(Base, TimestampMixin):
    __tablename__ = "judge_verdicts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("attempts.id"), nullable=False)
    verdict: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(40), nullable=False)
    confidence_label: Mapped[str] = mapped_column(String(40), nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False)
    details: Mapped[dict] = mapped_column(JsonType, nullable=False)


class FindingRecord(Base, TimestampMixin):
    __tablename__ = "findings"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    eval_id: Mapped[str] = mapped_column(String(120), nullable=False)
    attempt_id: Mapped[str | None] = mapped_column(String(120), index=True)
    state: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(120), nullable=False)
    severity: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    redacted_evidence: Mapped[str] = mapped_column(Text, nullable=False)
    judge_verdict: Mapped[dict | None] = mapped_column(JsonType)
    regression_recommended: Mapped[bool] = mapped_column(Boolean, default=True)


class ReportVersionRecord(Base, TimestampMixin):
    __tablename__ = "report_versions"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    finding_id: Mapped[str] = mapped_column(ForeignKey("findings.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    markdown: Mapped[str] = mapped_column(Text, nullable=False)
    approved: Mapped[bool] = mapped_column(default=False)
    review_state: Mapped[str] = mapped_column(String(80), default="draft")


class HumanReviewAction(Base, TimestampMixin):
    __tablename__ = "human_review_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    campaign_id: Mapped[str | None] = mapped_column(ForeignKey("campaign_runs.id"))
    finding_id: Mapped[str] = mapped_column(ForeignKey("findings.id"), nullable=False)
    operator_id: Mapped[str] = mapped_column(String(120), default="shared-operator")
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    finding_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    report_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    regression_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    rationale: Mapped[str | None] = mapped_column(Text)


class RegressionEvalRecord(Base, TimestampMixin):
    __tablename__ = "regression_evals"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    finding_id: Mapped[str] = mapped_column(ForeignKey("findings.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(80), nullable=False)
    eval_yaml: Mapped[dict] = mapped_column(JsonType, nullable=False)
    gitlab_branch: Mapped[str | None] = mapped_column(String(240))
    merge_request_payload: Mapped[dict | None] = mapped_column(JsonType)
    merge_request_url: Mapped[str | None] = mapped_column(Text)
    export_error: Mapped[str | None] = mapped_column(Text)


class GitLabMergeRequestRecord(Base, TimestampMixin):
    __tablename__ = "gitlab_merge_requests"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    regression_eval_id: Mapped[str] = mapped_column(
        ForeignKey("regression_evals.id"),
        nullable=False,
    )
    url: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(80), nullable=False)
    payload: Mapped[dict] = mapped_column(JsonType, nullable=False)


class ArtifactRecordTable(Base, TimestampMixin):
    __tablename__ = "artifacts"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    logical_path: Mapped[str] = mapped_column(Text, nullable=False)
    physical_path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    media_type: Mapped[str] = mapped_column(String(120), nullable=False)
    redacted: Mapped[bool] = mapped_column(default=True)


class ModelProfileRecord(Base, TimestampMixin):
    __tablename__ = "model_profiles"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    profile: Mapped[dict] = mapped_column(JsonType, nullable=False)


class PromptSnapshot(Base, TimestampMixin):
    __tablename__ = "prompt_snapshots"

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    role: Mapped[str] = mapped_column(String(80), nullable=False)
    hash: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt: Mapped[dict] = mapped_column(JsonType, nullable=False)


class CostUsageRecordTable(Base, TimestampMixin):
    __tablename__ = "cost_usage_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaign_runs.id"), nullable=False)
    attempt_id: Mapped[str | None] = mapped_column(String(120))
    eval_id: Mapped[str | None] = mapped_column(String(120), index=True)
    category: Mapped[str | None] = mapped_column(String(120), index=True)
    lane: Mapped[str | None] = mapped_column(String(40), index=True)
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    agent_role: Mapped[str] = mapped_column(String(80), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    provider_reported_cost: Mapped[float | None] = mapped_column(Float)
    dollar_cost_unavailable: Mapped[bool] = mapped_column(Boolean, default=False)
    runtime_ms: Mapped[int] = mapped_column(Integer, default=0)
    browser_lane_duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    replay_count: Mapped[int] = mapped_column(Integer, default=0)
    judge_escalation_count: Mapped[int] = mapped_column(Integer, default=0)

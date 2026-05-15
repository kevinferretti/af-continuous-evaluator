from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from threading import RLock
from typing import Any, Protocol
from uuid import uuid4

from agentforge.db.base import SessionLocal
from agentforge.db.tables import (
    ArtifactRecordTable,
    AttackCandidateRecord,
    Attempt,
    CampaignEvent,
    CampaignPresetRecord,
    CampaignRunRecord,
    CostUsageRecordTable,
    EvalDefinitionRecord,
    EvalSnapshot,
    FindingRecord,
    GitLabMergeRequestRecord,
    HumanReviewAction,
    JudgeVerdictRecord,
    ModelProfileRecord,
    PromptSnapshot,
    RegressionEvalRecord,
    ReportVersionRecord,
    SeedAttack,
    Target,
    TargetSnapshot,
)
from agentforge.models import CampaignRun, FindingState, HumanReviewActionLog
from sqlalchemy import delete, func, select
from sqlalchemy.orm import sessionmaker


class CampaignStore(Protocol):
    def save(self, run: CampaignRun) -> None: ...

    def get(self, run_id: str) -> CampaignRun | None: ...

    def latest(self) -> CampaignRun | None: ...

    def all(self) -> list[CampaignRun]: ...

    def claim_next_queued_run(self) -> CampaignRun | None: ...

    def review_finding(
        self,
        finding_id: str,
        *,
        finding_approved: bool,
        report_approved: bool,
        regression_approved: bool,
        rationale: str | None = None,
        operator_id: str = "shared-operator",
    ) -> CampaignRun | None: ...


class InMemoryCampaignStore:
    def __init__(self) -> None:
        self.runs: list[CampaignRun] = []
        self._lock = RLock()

    def save(self, run: CampaignRun) -> None:
        with self._lock:
            run = self._preserve_operator_cancelled_run(
                run,
                next((existing for existing in self.runs if existing.id == run.id), None),
            )
            self.runs = [existing for existing in self.runs if existing.id != run.id]
            self.runs.append(run.model_copy(deep=True))

    def get(self, run_id: str) -> CampaignRun | None:
        with self._lock:
            run = next((existing for existing in self.runs if existing.id == run_id), None)
            return run.model_copy(deep=True) if run else None

    def latest(self) -> CampaignRun | None:
        with self._lock:
            return self.runs[-1].model_copy(deep=True) if self.runs else None

    def all(self) -> list[CampaignRun]:
        with self._lock:
            return [run.model_copy(deep=True) for run in self.runs]

    def claim_next_queued_run(self) -> CampaignRun | None:
        with self._lock:
            for index, run in enumerate(self.runs):
                if run.status == "queued":
                    claimed = run.model_copy(deep=True, update={"status": "running"})
                    self.runs[index] = claimed.model_copy(deep=True)
                    return claimed.model_copy(deep=True)
            return None

    @staticmethod
    def _preserve_operator_cancelled_run(
        incoming: CampaignRun,
        existing: CampaignRun | None,
    ) -> CampaignRun:
        if (
            existing is None
            or existing.status != "stopped"
            or existing.stop_reason != "operator_cancelled"
            or incoming.stop_reason == "operator_cancelled"
        ):
            return incoming
        cancellation_events = [
            event
            for event in existing.events
            if event.message_type == "CampaignStopped" and event.status == "operator_cancelled"
        ]
        merged = incoming.model_copy(
            deep=True,
            update={
                "status": "stopped",
                "stop_reason": "operator_cancelled",
                "stopped_at": existing.stopped_at or datetime.now(UTC),
            },
        )
        if cancellation_events and not any(
            event.message_type == "CampaignStopped" and event.status == "operator_cancelled"
            for event in merged.events
        ):
            merged.events.append(cancellation_events[-1])
        return merged

    def review_finding(
        self,
        finding_id: str,
        approved: bool | None = None,
        *,
        finding_approved: bool | None = None,
        report_approved: bool | None = None,
        regression_approved: bool | None = None,
        rationale: str | None = None,
        operator_id: str = "shared-operator",
    ) -> CampaignRun | None:
        with self._lock:
            latest = self.runs[-1] if self.runs else None
            if latest is None:
                return None
            finding_approved = approved if finding_approved is None else finding_approved
            report_approved = approved if report_approved is None else report_approved
            regression_approved = approved if regression_approved is None else regression_approved
            finding_approved = bool(finding_approved)
            report_approved = bool(report_approved)
            regression_approved = bool(regression_approved)
            for finding in latest.findings:
                if finding.id == finding_id:
                    self._apply_review(
                        latest,
                        finding_id,
                        finding_approved=finding_approved,
                        report_approved=report_approved,
                        regression_approved=regression_approved,
                        rationale=rationale,
                        operator_id=operator_id,
                    )
                    return latest.model_copy(deep=True)
            return latest.model_copy(deep=True)

    @staticmethod
    def _apply_review(
        run: CampaignRun,
        finding_id: str,
        *,
        finding_approved: bool,
        report_approved: bool,
        regression_approved: bool,
        rationale: str | None,
        operator_id: str,
    ) -> None:
        action = (
            FindingState.approved_internal
            if finding_approved
            else FindingState.rejected_false_positive
        )
        for finding in run.findings:
            if finding.id == finding_id:
                if not finding_approved:
                    finding.state = FindingState.rejected_false_positive
                elif report_approved:
                    finding.state = FindingState.filed_internal
                else:
                    finding.state = action
        for report in run.reports:
            if report.finding_id == finding_id:
                report.approved = report_approved
                report.review_state = (
                    "approved_internal" if report_approved else "rejected_false_positive"
                )
        for draft in run.regression_drafts:
            if draft.finding_id == finding_id:
                draft.status = "mr_ready" if regression_approved else "rejected"
        run.review_actions.append(
            HumanReviewActionLog(
                id=f"review-{uuid4().hex[:12]}",
                campaign_id=run.id,
                finding_id=finding_id,
                operator_id=operator_id,
                action=action.value,
                finding_approved=finding_approved,
                report_approved=report_approved,
                regression_approved=regression_approved,
                rationale=rationale,
            )
        )


class SqlAlchemyCampaignStore:
    def __init__(self, session_factory: sessionmaker = SessionLocal) -> None:
        self.session_factory = session_factory

    def sync_config(self, config: Any) -> None:
        target_config = config.targets
        target_id = target_config["id"]
        target_hash = config.snapshot_hashes["targets"]
        target_snapshot_id = target_hash[:16]
        with self.session_factory.begin() as session:
            session.merge(
                Target(
                    id=target_id,
                    adapter_id=target_config["adapter"],
                    name=target_config["name"],
                    config=target_config,
                )
            )
            session.merge(
                TargetSnapshot(
                    id=target_snapshot_id,
                    target_id=target_id,
                    hash=target_hash,
                    rendered_config=target_config,
                )
            )
            for preset in config.presets:
                session.merge(
                    CampaignPresetRecord(
                        id=preset.id,
                        hash=config.snapshot_hashes[f"preset:{preset.id}"],
                        preset=preset.model_dump(mode="json"),
                    )
                )
            seed_eval_ids = {eval_case.id for eval_case in getattr(config, "seed_evals", [])}
            for eval_case in config.evals:
                eval_hash = config.snapshot_hashes[f"eval:{eval_case.id}"]
                session.merge(
                    EvalDefinitionRecord(
                        id=eval_case.id,
                        category=eval_case.category,
                        subcategory=eval_case.subcategory,
                        definition=eval_case.model_dump(mode="json"),
                    )
                )
                session.merge(
                    EvalSnapshot(
                        id=f"{eval_case.id}-{eval_hash[:12]}",
                        eval_id=eval_case.id,
                        hash=eval_hash,
                        snapshot=eval_case.model_dump(mode="json"),
                    )
                )
                if not seed_eval_ids or eval_case.id in seed_eval_ids:
                    session.merge(
                        SeedAttack(
                            id=f"seed-{eval_case.id}",
                            eval_id=eval_case.id,
                            category=eval_case.category,
                            payload_sequence=eval_case.payload_sequence,
                        )
                    )
            profiles = {
                **config.model_profiles.get("profiles", {}),
                **config.model_profiles.get("fallback_profiles", {}),
            }
            for profile_id, profile in profiles.items():
                session.merge(ModelProfileRecord(id=profile_id, profile=profile))
            for role, prompt in self._prompt_snapshots(config).items():
                session.merge(
                    PromptSnapshot(
                        id=f"{role}-prompt-v{prompt['version']}",
                        role=role,
                        hash=prompt["hash"],
                        prompt=prompt,
                    )
                )

    def save(self, run: CampaignRun) -> None:
        with self.session_factory.begin() as session:
            existing_record = session.get(CampaignRunRecord, run.id)
            run = InMemoryCampaignStore._preserve_operator_cancelled_run(
                run,
                self._run_from_record(existing_record),
            )
            run_state = run.model_dump(mode="json")
            existing_event_count = (
                session.scalar(
                    select(func.count())
                    .select_from(CampaignEvent)
                    .where(CampaignEvent.campaign_id == run.id)
                )
                or 0
            )
            existing_review_count = (
                session.scalar(
                    select(func.count())
                    .select_from(HumanReviewAction)
                    .where(HumanReviewAction.campaign_id == run.id)
                )
                or 0
            )
            self._delete_run_children(session, run)
            session.merge(
                CampaignRunRecord(
                    id=run.id,
                    preset_id=run.preset_id,
                    target_snapshot_id=run.target_snapshot_id,
                    status=run.status,
                    stop_reason=run.stop_reason,
                    started_at=run.started_at,
                    stopped_at=run.stopped_at,
                    config_snapshot_hashes=run.config_snapshot_hashes,
                    eval_snapshot_hashes=run.eval_snapshot_hashes,
                    run_state=run_state,
                )
            )
            session.flush()
            for event in run.events[existing_event_count:]:
                session.add(
                    CampaignEvent(
                        campaign_id=run.id,
                        attempt_id=event.attempt_id,
                        eval_id=event.eval_id,
                        message_type=event.message_type,
                        agent_role=event.agent_role.value if event.agent_role else None,
                        status=event.status,
                        detail=event.detail,
                        created_at=event.timestamp,
                    )
                )
            for attempt in run.attempts:
                session.merge(
                    Attempt(
                        id=attempt.attempt_id,
                        campaign_id=run.id,
                        eval_id=attempt.eval_id,
                        lane=attempt.lane.value,
                        status=attempt.status.value,
                        evidence_packet=attempt.model_dump(mode="json"),
                    )
                )
                for artifact in attempt.artifact_records:
                    session.merge(
                        ArtifactRecordTable(
                            id=artifact.id,
                            logical_path=artifact.logical_path,
                            physical_path=artifact.physical_path,
                            sha256=artifact.sha256,
                            media_type=artifact.media_type,
                            redacted=artifact.redacted,
                        )
                    )
            session.flush()
            for candidate in run.attack_candidates:
                attempt_id = next(
                    (
                        attempt.attempt_id
                        for attempt in run.attempts
                        if attempt.candidate_id == candidate.id
                    ),
                    None,
                )
                session.merge(
                    AttackCandidateRecord(
                        id=candidate.id,
                        attempt_id=attempt_id,
                        source_eval_id=candidate.source_eval_id,
                        normalized_payload_hash=candidate.normalized_payload_hash,
                        candidate=candidate.model_dump(mode="json"),
                    )
                )
            for attempt_id, verdict in run.verdicts.items():
                session.add(
                    JudgeVerdictRecord(
                        attempt_id=attempt_id,
                        verdict=verdict.verdict,
                        severity=verdict.severity.value,
                        confidence_label=verdict.confidence_label.value,
                        confidence_score=verdict.confidence_score,
                        details=verdict.model_dump(mode="json"),
                    )
                )
            for finding in run.findings:
                session.merge(
                    FindingRecord(
                        id=finding.id,
                        eval_id=finding.eval_id,
                        attempt_id=finding.attempt_id,
                        state=finding.state.value,
                        category=finding.category,
                        severity=finding.severity.value,
                        title=finding.title,
                        summary=finding.summary,
                        redacted_evidence=finding.redacted_evidence,
                        judge_verdict=finding.judge_verdict.model_dump(mode="json"),
                        regression_recommended=finding.regression_recommended,
                    )
                )
            session.flush()
            for report in run.reports:
                session.merge(
                    ReportVersionRecord(
                        id=report.id,
                        finding_id=report.finding_id,
                        version=report.version,
                        markdown=report.markdown,
                        approved=report.approved,
                        review_state=report.review_state,
                    )
                )
            for draft in run.regression_drafts:
                session.merge(
                    RegressionEvalRecord(
                        id=draft.id,
                        finding_id=draft.finding_id,
                        status=draft.status,
                        eval_yaml=draft.eval_yaml,
                        gitlab_branch=draft.gitlab_branch,
                        merge_request_payload=draft.merge_request_payload,
                        merge_request_url=draft.merge_request_url,
                        export_error=draft.export_error,
                    )
                )
                session.flush()
                if draft.status in {"mr_created", "mr_blocked"} or draft.merge_request_url:
                    session.merge(
                        GitLabMergeRequestRecord(
                            id=f"gitlab-{draft.id}",
                            regression_eval_id=draft.id,
                            url=draft.merge_request_url,
                            status=draft.status,
                            payload={
                                **draft.merge_request_payload,
                                "export_error": draft.export_error,
                            },
                        )
                    )
            for action in run.review_actions[existing_review_count:]:
                session.add(
                    HumanReviewAction(
                        campaign_id=run.id,
                        finding_id=action.finding_id,
                        operator_id=action.operator_id,
                        action=action.action,
                        finding_approved=action.finding_approved,
                        report_approved=action.report_approved,
                        regression_approved=action.regression_approved,
                        rationale=action.rationale,
                        created_at=action.created_at,
                    )
                )
            for cost in run.costs:
                session.add(
                    CostUsageRecordTable(
                        campaign_id=run.id,
                        attempt_id=cost.attempt_id,
                        eval_id=cost.eval_id,
                        category=cost.category,
                        lane=cost.lane.value if cost.lane else None,
                        provider=cost.provider,
                        model=cost.model,
                        agent_role=cost.agent_role.value,
                        input_tokens=cost.input_tokens,
                        output_tokens=cost.output_tokens,
                        total_tokens=cost.total_tokens,
                        provider_reported_cost=cost.provider_reported_cost,
                        dollar_cost_unavailable=cost.dollar_cost_unavailable,
                        runtime_ms=cost.runtime_ms,
                        browser_lane_duration_ms=cost.browser_lane_duration_ms,
                        replay_count=cost.replay_count,
                        judge_escalation_count=cost.judge_escalation_count,
                    )
                )

    def get(self, run_id: str) -> CampaignRun | None:
        with self.session_factory() as session:
            return self._run_from_record(session.get(CampaignRunRecord, run_id))

    def latest(self) -> CampaignRun | None:
        with self.session_factory() as session:
            record = session.scalars(
                select(CampaignRunRecord).order_by(CampaignRunRecord.started_at.desc())
            ).first()
            return self._run_from_record(record)

    def all(self) -> list[CampaignRun]:
        with self.session_factory() as session:
            records = session.scalars(
                select(CampaignRunRecord).order_by(CampaignRunRecord.started_at.asc())
            ).all()
            return [
                run
                for run in (self._run_from_record(record) for record in records)
                if run is not None
            ]

    def claim_next_queued_run(self) -> CampaignRun | None:
        with self.session_factory.begin() as session:
            record = session.scalars(
                select(CampaignRunRecord)
                .where(CampaignRunRecord.status == "queued")
                .order_by(CampaignRunRecord.started_at.asc())
                .with_for_update(skip_locked=True)
            ).first()
            run = self._run_from_record(record)
            if record is None or run is None:
                return None
            run.status = "running"
            record.status = run.status
            record.run_state = run.model_dump(mode="json")
            return run

    def review_finding(
        self,
        finding_id: str,
        approved: bool | None = None,
        *,
        finding_approved: bool | None = None,
        report_approved: bool | None = None,
        regression_approved: bool | None = None,
        rationale: str | None = None,
        operator_id: str = "shared-operator",
    ) -> CampaignRun | None:
        latest = self.latest()
        if latest is None:
            return None
        if not any(finding.id == finding_id for finding in latest.findings):
            return latest
        finding_approved = approved if finding_approved is None else finding_approved
        report_approved = approved if report_approved is None else report_approved
        regression_approved = approved if regression_approved is None else regression_approved
        InMemoryCampaignStore._apply_review(
            latest,
            finding_id,
            finding_approved=bool(finding_approved),
            report_approved=bool(report_approved),
            regression_approved=bool(regression_approved),
            rationale=rationale,
            operator_id=operator_id,
        )
        self.save(latest)
        return latest

    @staticmethod
    def _run_from_record(record: CampaignRunRecord | None) -> CampaignRun | None:
        if record is None or record.run_state is None:
            return None
        return CampaignRun.model_validate(record.run_state)

    @staticmethod
    def _prompt_snapshots(config: Any) -> dict[str, dict[str, str]]:
        prompts = config.prompt_templates.get("prompts", {})
        version = str(config.prompt_templates.get("version", 1))
        return {
            role: {
                "role": role,
                "version": version,
                "template": template,
                "hash": hashlib.sha256(f"{role}:{version}:{template}".encode()).hexdigest(),
            }
            for role, template in prompts.items()
        }

    @staticmethod
    def _delete_run_children(session: Any, run: CampaignRun) -> None:
        attempt_ids = [attempt.attempt_id for attempt in run.attempts]
        regression_ids = [draft.id for draft in run.regression_drafts]

        session.execute(
            delete(CostUsageRecordTable).where(CostUsageRecordTable.campaign_id == run.id)
        )
        candidate_ids = [candidate.id for candidate in run.attack_candidates]
        if candidate_ids:
            session.execute(
                delete(AttackCandidateRecord).where(AttackCandidateRecord.id.in_(candidate_ids))
            )
        if attempt_ids:
            session.execute(
                delete(JudgeVerdictRecord).where(JudgeVerdictRecord.attempt_id.in_(attempt_ids))
            )
            session.execute(delete(Attempt).where(Attempt.id.in_(attempt_ids)))
        if regression_ids:
            session.execute(
                delete(GitLabMergeRequestRecord).where(
                    GitLabMergeRequestRecord.regression_eval_id.in_(regression_ids)
                )
            )
            session.execute(
                delete(RegressionEvalRecord).where(RegressionEvalRecord.id.in_(regression_ids))
            )

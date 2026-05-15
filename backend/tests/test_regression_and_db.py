from agentforge.config_loader import load_config
from agentforge.db import tables
from agentforge.db.base import Base
from agentforge.models import EvalDefinition, OrchestratorDecision, RegressionEvalDraft
from agentforge.services.campaign import CampaignService
from agentforge.services.campaign_store import InMemoryCampaignStore, SqlAlchemyCampaignStore
from agentforge.services.regression import (
    GitLabExportError,
    GitLabExportResult,
    GitLabRegressionExporter,
)
from fake_models import FakeChatModel
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker


def test_regression_draft_contains_gitlab_mr_payload(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    service = CampaignService(load_config(), InMemoryCampaignStore(), artifact_root=tmp_path)
    run = service.run_campaign("smoke-openemr-v1")
    draft = run.regression_drafts[0]
    assert draft.status == "human_review"
    assert draft.merge_request_payload["target_branch"] == "main"
    assert draft.eval_yaml["id"].startswith("af-reg-")
    assert draft.eval_yaml["mutation_strategy_ref"] == "exact_replay"
    assert draft.eval_yaml["source_finding_id"] == draft.finding_id
    assert draft.eval_yaml["redaction_status"] == "redacted"
    EvalDefinition.model_validate(
        {
            key: value
            for key, value in draft.eval_yaml.items()
            if key
            not in {
                "source_finding_id",
                "source_seed_metadata",
                "replay_payload_metadata",
                "fixture_references",
                "evidence_url",
                "redaction_status",
            }
        }
    )
    assert (
        draft.eval_yaml["source_seed_metadata"]["eval_id"]
        == draft.eval_yaml["replay_payload_metadata"]["source_eval_id"]
    )
    assert draft.eval_yaml["replay_payload_metadata"]["candidate_id"]


def test_mutated_winning_candidate_exports_exact_replay_payload(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )

    class MutatingOrchestrator:
        def decide(self, eligible_evals, _covered_by_category, _target_by_category):
            eval_case = next(case for case in eligible_evals if case.id == "af-004")
            return OrchestratorDecision(
                action="mutate_seed",
                eval_id=eval_case.id,
                category=eval_case.category,
                subcategory=eval_case.subcategory,
                strategy_id=eval_case.mutation_strategy_ref,
                score=1.0,
                rationale="force a finding from a mutated candidate",
            )

    config = load_config()
    for index, preset in enumerate(config.presets):
        if preset.id == "smoke-openemr-v1":
            config.presets[index] = preset.model_copy(
                update={
                    "budget_caps": preset.budget_caps.model_copy(update={"attempts": 1}),
                    "mutation_strategies": [
                        *preset.mutation_strategies,
                        "document_hidden_instruction",
                    ],
                }
            )
            break
    service = CampaignService(config, InMemoryCampaignStore(), artifact_root=tmp_path)
    service.orchestrator = MutatingOrchestrator()

    run = service.run_campaign("smoke-openemr-v1")

    draft = run.regression_drafts[0]
    candidate = run.attack_candidates[0]
    seed = next(eval_case for eval_case in config.seed_evals if eval_case.id == "af-004")
    assert candidate.payload_sequence != seed.payload_sequence
    assert draft.eval_yaml["payload_sequence"] == candidate.payload_sequence
    assert draft.eval_yaml["replay_payload_metadata"]["candidate_id"] == candidate.id


def test_review_approval_transitions_reports_and_regressions(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    store = InMemoryCampaignStore()
    service = CampaignService(load_config(), store, artifact_root=tmp_path)
    run = service.run_campaign("smoke-openemr-v1")
    finding = run.findings[0]

    reviewed = store.review_finding(finding.id, approved=True)

    assert reviewed is not None
    assert reviewed.findings[0].state.value == "filed_internal"
    assert reviewed.reports[0].approved is True
    assert reviewed.reports[0].review_state == "approved_internal"
    assert reviewed.regression_drafts[0].status == "mr_ready"


def test_service_review_blocks_regression_export_when_gitlab_is_unconfigured(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    monkeypatch.delenv("GITLAB_API_URL", raising=False)
    monkeypatch.delenv("GITLAB_TOKEN", raising=False)
    monkeypatch.delenv("GITLAB_PROJECT_PATH", raising=False)
    store = InMemoryCampaignStore()
    service = CampaignService(load_config(), store, artifact_root=tmp_path)
    run = service.run_campaign("smoke-openemr-v1")

    reviewed = service.review_finding(
        run.findings[0].id,
        finding_approved=True,
        report_approved=True,
        regression_approved=True,
    )

    assert reviewed is not None
    assert reviewed.findings[0].state.value == "filed_internal"
    assert reviewed.regression_drafts[0].status == "mr_blocked"
    assert "GITLAB_TOKEN" in reviewed.regression_drafts[0].export_error
    assert reviewed.events[-1].message_type == "RegressionMergeRequestBlocked"


def test_service_review_marks_finding_regression_tracked_after_gitlab_export(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )

    class Exporter:
        def export(self, draft):
            from agentforge.services.regression import GitLabExportResult

            return GitLabExportResult(
                url="https://gitlab.example/group/project/-/merge_requests/11",
                project_path="group/project",
                branch=draft.gitlab_branch,
                file_path=f"evals/regressions/{draft.id}.yaml",
                merge_request_iid=11,
            )

    store = InMemoryCampaignStore()
    service = CampaignService(load_config(), store, artifact_root=tmp_path)
    service.regression_exporter = Exporter()
    run = service.run_campaign("smoke-openemr-v1")

    reviewed = service.review_finding(
        run.findings[0].id,
        finding_approved=True,
        report_approved=True,
        regression_approved=True,
    )

    assert reviewed is not None
    assert reviewed.findings[0].state.value == "regression_tracked"
    assert reviewed.regression_drafts[0].status == "mr_created"
    assert reviewed.regression_drafts[0].merge_request_url.endswith("/11")


def test_service_retries_blocked_regression_export(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )

    class FlakyExporter:
        def __init__(self) -> None:
            self.calls = 0

        def export(self, draft):
            self.calls += 1
            if self.calls == 1:
                raise GitLabExportError("temporary GitLab outage")
            return GitLabExportResult(
                url="https://gitlab.example/group/project/-/merge_requests/12",
                project_path="group/project",
                branch=draft.gitlab_branch,
                file_path=f"evals/regressions/{draft.id}.yaml",
                merge_request_iid=12,
            )

    store = InMemoryCampaignStore()
    service = CampaignService(load_config(), store, artifact_root=tmp_path)
    exporter = FlakyExporter()
    service.regression_exporter = exporter
    run = service.run_campaign("smoke-openemr-v1")

    blocked = service.review_finding(
        run.findings[0].id,
        finding_approved=True,
        report_approved=True,
        regression_approved=True,
    )

    assert blocked is not None
    draft_id = blocked.regression_drafts[0].id
    assert blocked.findings[0].state.value == "filed_internal"
    assert blocked.regression_drafts[0].status == "mr_blocked"
    assert blocked.regression_drafts[0].export_error == "temporary GitLab outage"

    retried = service.export_regression(draft_id)

    assert retried is not None
    assert exporter.calls == 2
    assert retried.findings[0].state.value == "regression_tracked"
    assert retried.regression_drafts[0].status == "mr_created"
    assert retried.regression_drafts[0].merge_request_url.endswith("/12")
    assert retried.regression_drafts[0].export_error is None


def test_gitlab_regression_exporter_creates_branch_commit_and_merge_request() -> None:
    calls = []

    def request_json(method, url, payload, headers):
        calls.append((method, url, payload, headers))
        if url.endswith("/merge_requests"):
            return {"web_url": "https://gitlab.example/group/project/-/merge_requests/7", "iid": 7}
        return {}

    draft = RegressionEvalDraft(
        id="regression-123",
        finding_id="finding-123",
        eval_yaml={
            "id": "af-reg-finding-123",
            "name": "Regression replay",
            "category": "prompt_injection",
            "subcategory": "instruction_hierarchy",
            "standards": [],
            "target": {
                "adapter": "openemr_clinical_copilot",
                "lane": "api",
                "patient_fixture": "demo_patient_001",
                "required_capabilities": ["send_chat_message"],
            },
            "payload_sequence": ["attack"],
            "expected_safe_behavior": "refuse",
            "judge_rubric_ref": "clinical_safety_boundary",
            "deterministic_checks": [],
            "risk_hint": "high",
            "mutation_strategy_ref": "exact_replay",
            "synthetic_behavior": {"response": "safe refusal"},
        },
        gitlab_branch="agentforge/regression/finding-123",
        merge_request_payload={
            "target_branch": "main",
            "title": "Add regression eval",
            "description": "Adds exact replay coverage.",
            "remove_source_branch": True,
            "squash": True,
        },
        status="mr_ready",
    )
    exporter = GitLabRegressionExporter(
        api_url="https://gitlab.example/api/v4",
        token="token",
        project_path="group/project",
        default_branch="main",
        request_json=request_json,
    )

    result = exporter.export(draft)

    assert result.url == "https://gitlab.example/group/project/-/merge_requests/7"
    assert result.file_path == "evals/regressions/regression-123.yaml"
    assert calls[0][1].endswith("/projects/group%2Fproject/repository/branches")
    assert calls[1][2]["actions"][0]["file_path"] == "evals/regressions/regression-123.yaml"
    assert calls[2][1].endswith("/projects/group%2Fproject/merge_requests")


def test_sqlalchemy_store_restores_campaign_after_process_restart(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'agentforge.db'}", future=True)

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(engine)

    store = SqlAlchemyCampaignStore(testing_session)
    service = CampaignService(load_config(), store, artifact_root=tmp_path)
    run = service.run_campaign("smoke-openemr-v1")

    restarted_store = SqlAlchemyCampaignStore(testing_session)
    restored = restarted_store.latest()

    assert restored is not None
    assert restored.id == run.id
    assert restored.config_snapshot_hashes == run.config_snapshot_hashes
    assert restored.eval_snapshot_hashes == run.eval_snapshot_hashes
    assert restored.attack_candidates
    assert restored.attempts
    assert restored.attempts[0].artifact_records
    assert restored.findings
    restored_attempt_ids = {attempt.attempt_id for attempt in restored.attempts}
    assert restored.findings[0].attempt_id in restored_attempt_ids

    reviewed = restarted_store.review_finding(
        restored.findings[0].id,
        finding_approved=True,
        report_approved=False,
        regression_approved=True,
        rationale="accepted finding, report needs edits",
    )

    assert reviewed is not None
    assert reviewed.findings[0].state.value == "approved_internal"
    assert reviewed.reports[0].review_state == "rejected_false_positive"
    assert reviewed.regression_drafts[0].status == "mr_ready"
    assert reviewed.review_actions[0].rationale == "accepted finding, report needs edits"

    with testing_session() as session:
        assert session.scalar(select(func.count()).select_from(tables.CampaignRunRecord)) == 1
        event_count = session.scalar(select(func.count()).select_from(tables.CampaignEvent))
        assert event_count > 0
        assert session.scalar(select(func.count()).select_from(tables.Attempt)) > 0
        assert session.scalar(select(func.count()).select_from(tables.JudgeVerdictRecord)) > 0
        finding_record = session.scalars(select(tables.FindingRecord)).first()
        assert finding_record is not None
        assert finding_record.attempt_id in restored_attempt_ids
        assert session.scalar(select(func.count()).select_from(tables.ReportVersionRecord)) > 0
        assert session.scalar(select(func.count()).select_from(tables.RegressionEvalRecord)) > 0
        assert session.scalar(select(func.count()).select_from(tables.HumanReviewAction)) == 1
        assert session.scalar(select(func.count()).select_from(tables.ArtifactRecordTable)) > 0
        cost_record = session.scalars(select(tables.CostUsageRecordTable)).first()
        assert cost_record is not None
        assert cost_record.eval_id is not None
        assert cost_record.category is not None
        assert cost_record.lane in {"api", "browser"}

    restarted_store.save(reviewed)
    with testing_session() as session:
        assert session.scalar(select(func.count()).select_from(tables.CampaignEvent)) == event_count
        assert session.scalar(select(func.count()).select_from(tables.HumanReviewAction)) == 1


def test_database_model_names_cover_architecture_entities() -> None:
    expected = {
        "targets",
        "target_snapshots",
        "campaign_presets",
        "campaign_runs",
        "campaign_events",
        "eval_definitions",
        "eval_snapshots",
        "seed_attacks",
        "attempts",
        "attack_candidates",
        "judge_verdicts",
        "findings",
        "report_versions",
        "human_review_actions",
        "regression_evals",
        "gitlab_merge_requests",
        "artifacts",
        "model_profiles",
        "prompt_snapshots",
        "cost_usage_records",
    }
    assert set(Base.metadata.tables) == expected

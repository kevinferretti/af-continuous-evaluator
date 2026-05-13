from agentforge.config_loader import load_config
from agentforge.services.campaign import CampaignService
from agentforge.services.campaign_store import InMemoryCampaignStore
from fake_models import FakeChatModel


def test_regression_draft_contains_gitlab_mr_payload(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    service = CampaignService(load_config(), InMemoryCampaignStore(), artifact_root=tmp_path)
    run = service.run_campaign("smoke-openemr-v1")
    draft = run.regression_drafts[0]
    assert draft.status == "mr_ready"
    assert draft.merge_request_payload["target_branch"] == "main"
    assert draft.eval_yaml["source_finding_id"] == draft.finding_id
    assert draft.eval_yaml["redaction_status"] == "redacted"


def test_database_model_names_cover_architecture_entities() -> None:
    from agentforge.db import tables  # noqa: F401
    from agentforge.db.base import Base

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

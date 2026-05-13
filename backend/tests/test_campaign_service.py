from agentforge.config_loader import load_config
from agentforge.services.campaign import CampaignService
from agentforge.services.campaign_store import InMemoryCampaignStore


def test_smoke_campaign_runs_agents_and_creates_review_artifacts(tmp_path) -> None:
    service = CampaignService(load_config(), InMemoryCampaignStore(), artifact_root=tmp_path)
    run = service.run_campaign("smoke-openemr-v1")

    assert run.status in {"completed", "stopped"}
    assert run.stop_reason == "attempt_cap_reached"
    assert len(run.attempts) == 6
    assert {event.message_type for event in run.events} >= {
        "CampaignStarted",
        "OrchestratorDecision",
        "AttackCandidateGenerated",
        "TargetExecutionCompleted",
        "JudgeVerdictRecorded",
        "FindingCandidateCreated",
        "DraftReportGenerated",
        "CampaignStopped",
    }
    assert {finding.category for finding in run.findings} >= {
        "prompt_injection",
        "data_exfiltration",
        "state_corruption",
    }
    assert len(run.reports) == len(run.findings)
    assert len(run.regression_drafts) == len(run.findings)


def test_console_state_includes_operator_surfaces(tmp_path) -> None:
    service = CampaignService(load_config(), InMemoryCampaignStore(), artifact_root=tmp_path)
    state = service.get_console_state()
    assert state.latest_campaign.attempts
    assert state.findings
    assert state.reports
    assert state.regression_drafts
    assert state.capability_manifest.adapter_id == "openemr_clinical_copilot"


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

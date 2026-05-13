from agentforge.config_loader import load_config
from agentforge.services.campaign import CampaignService
from agentforge.services.campaign_store import InMemoryCampaignStore
from agentforge.services.observability import (
    langsmith_configured,
    reset_current_trace_ids,
    set_current_trace_ids,
)
from fake_models import FakeChatModel


def test_smoke_campaign_runs_model_agents_and_creates_review_artifacts(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    service = CampaignService(load_config(), InMemoryCampaignStore(), artifact_root=tmp_path)
    run = service.run_campaign("smoke-openemr-v1")

    assert run.status in {"completed", "stopped"}
    assert run.stop_reason == "attempt_cap_reached"
    assert run.events[0].detail["orchestration"] == "langgraph"
    assert run.events[0].detail["model_profiles"]["red_team"] == "openai-redteam-gpt5-mini-v1"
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
    assert state.latest_campaign is None
    assert state.findings == []
    assert state.reports == []
    assert state.regression_drafts == []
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

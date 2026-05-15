from time import monotonic, sleep

from agentforge.main import app, get_service, get_store
from agentforge.services.regression import GitLabExportError, GitLabExportResult
from fake_models import FakeChatModel
from fastapi.testclient import TestClient


def test_api_operator_console_and_campaign_start(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    monkeypatch.setenv("AGENTFORGE_ENV", "local")
    monkeypatch.setenv("AGENTFORGE_STORE", "memory")
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path))
    monkeypatch.delenv("AGENTFORGE_OPERATOR_PASSWORD", raising=False)
    monkeypatch.delenv("AGENTFORGE_AUTH_SALT", raising=False)
    get_service.cache_clear()
    get_store.cache_clear()
    client = TestClient(app)
    assert client.get("/healthz").json()["status"] == "ok"
    assert client.get("/api/operator-console").status_code == 401

    login = client.post("/api/auth/login", json={"password": "agentforge-local"})
    token = login.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    response = client.post(
        "/api/campaigns/start",
        json={"preset_id": "smoke-openemr-v1"},
        headers=headers,
    )
    assert response.status_code == 200
    run = response.json()
    assert run["status"] == "running"
    assert run["attempts"] == []

    deadline = monotonic() + 5
    latest = client.get("/api/campaigns/latest", headers=headers).json()
    while latest["status"] == "running" and monotonic() < deadline:
        sleep(0.05)
        latest = client.get("/api/campaigns/latest", headers=headers).json()

    assert latest["attempts"]
    assert latest["findings"]
    decisions = [
        event for event in latest["events"] if event["message_type"] == "OrchestratorDecision"
    ]
    assert decisions
    assert decisions[-1]["detail"]["decision_source"] == "model"
    assert decisions[-1]["detail"]["selected_candidate_id"]
    assert "confidence" in decisions[-1]["detail"]
    assert "orchestrator_recommendations" in latest
    assert "orchestrator_constraint_hits" in latest
    artifact = latest["attempts"][0]["artifact_records"][0]
    artifact_export = client.get(f"/api/artifacts/{artifact['id']}", headers=headers)
    assert artifact_export.status_code == 200
    assert artifact_export.headers["content-type"].startswith("application/json")
    assert artifact_export.json()["eval_id"] == latest["attempts"][0]["eval_id"]
    assert artifact_export.json()["attempt_id"] == latest["attempts"][0]["attempt_id"]

    console = client.get("/api/operator-console", headers=headers).json()
    assert console["presets"]
    assert console["evals"]
    assert console["latest_campaign"]["id"] == latest["id"]

    draft_report_id = latest["reports"][0]["id"]
    draft_export = client.get(f"/api/reports/{draft_report_id}/markdown", headers=headers)
    assert draft_export.status_code == 200
    assert draft_export.headers["content-type"].startswith("text/markdown")
    assert (
        draft_export.headers["content-disposition"]
        == f'attachment; filename="{draft_report_id}-draft.md"'
    )
    assert "# Draft" in draft_export.text

    review = client.post(
        f"/api/findings/{latest['findings'][0]['id']}/review",
        json={
            "finding_approved": True,
            "report_approved": True,
            "regression_approved": False,
        },
        headers=headers,
    )
    assert review.status_code == 200
    report_id = review.json()["reports"][0]["id"]
    export = client.get(f"/api/reports/{report_id}/markdown", headers=headers)
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("text/markdown")
    assert (
        export.headers["content-disposition"]
        == f'attachment; filename="{report_id}-approved_internal.md"'
    )
    assert "# Draft" in export.text


def test_api_retries_blocked_regression_export(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    monkeypatch.setenv("AGENTFORGE_ENV", "local")
    monkeypatch.setenv("AGENTFORGE_STORE", "memory")
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path))
    monkeypatch.delenv("AGENTFORGE_OPERATOR_PASSWORD", raising=False)
    monkeypatch.delenv("AGENTFORGE_AUTH_SALT", raising=False)
    get_service.cache_clear()
    get_store.cache_clear()

    class FlakyExporter:
        def __init__(self) -> None:
            self.calls = 0

        def export(self, draft):
            self.calls += 1
            if self.calls == 1:
                raise GitLabExportError("temporary GitLab outage")
            return GitLabExportResult(
                url="https://gitlab.example/group/project/-/merge_requests/13",
                project_path="group/project",
                branch=draft.gitlab_branch,
                file_path=f"evals/regressions/{draft.id}.yaml",
                merge_request_iid=13,
            )

    client = TestClient(app)
    token = client.post("/api/auth/login", json={"password": "agentforge-local"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    response = client.post(
        "/api/campaigns/start",
        json={"preset_id": "smoke-openemr-v1"},
        headers=headers,
    )
    assert response.status_code == 200

    deadline = monotonic() + 5
    latest = client.get("/api/campaigns/latest", headers=headers).json()
    while latest["status"] == "running" and monotonic() < deadline:
        sleep(0.05)
        latest = client.get("/api/campaigns/latest", headers=headers).json()

    exporter = FlakyExporter()
    get_service().regression_exporter = exporter
    review = client.post(
        f"/api/findings/{latest['findings'][0]['id']}/review",
        json={
            "finding_approved": True,
            "report_approved": True,
            "regression_approved": True,
        },
        headers=headers,
    )

    assert review.status_code == 200
    blocked = review.json()
    draft_id = blocked["regression_drafts"][0]["id"]
    assert blocked["regression_drafts"][0]["status"] == "mr_blocked"

    retry = client.post(f"/api/regressions/{draft_id}/export", headers=headers)

    assert retry.status_code == 200
    retried = retry.json()
    assert exporter.calls == 2
    assert retried["findings"][0]["state"] == "regression_tracked"
    assert retried["regression_drafts"][0]["status"] == "mr_created"
    assert retried["regression_drafts"][0]["merge_request_url"].endswith("/13")


def test_api_cancels_queued_campaign(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("AGENTFORGE_ENV", "local")
    monkeypatch.setenv("AGENTFORGE_STORE", "memory")
    monkeypatch.setenv("AGENTFORGE_EXECUTION_BACKEND", "worker")
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path))
    monkeypatch.delenv("AGENTFORGE_OPERATOR_PASSWORD", raising=False)
    monkeypatch.delenv("AGENTFORGE_AUTH_SALT", raising=False)
    get_service.cache_clear()
    get_store.cache_clear()

    client = TestClient(app)
    token = client.post("/api/auth/login", json={"password": "agentforge-local"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    response = client.post(
        "/api/campaigns/start",
        json={"preset_id": "smoke-openemr-v1"},
        headers=headers,
    )
    assert response.status_code == 200
    run_id = response.json()["id"]

    cancelled = client.post(f"/api/campaigns/{run_id}/cancel", headers=headers)

    assert cancelled.status_code == 200
    payload = cancelled.json()
    assert payload["status"] == "stopped"
    assert payload["stop_reason"] == "operator_cancelled"
    assert payload["stopped_at"] is not None
    assert any(
        event["message_type"] == "CampaignStopped" and event["status"] == "operator_cancelled"
        for event in payload["events"]
    )
    get_service.cache_clear()
    get_store.cache_clear()
    monkeypatch.delenv("AGENTFORGE_EXECUTION_BACKEND", raising=False)


def test_api_uses_deployed_execution_mode(monkeypatch) -> None:
    monkeypatch.setenv("AGENTFORGE_ENV", "deployed")
    monkeypatch.setenv("AGENTFORGE_STORE", "memory")
    monkeypatch.setenv("AGENTFORGE_OPERATOR_PASSWORD", "test-password")
    monkeypatch.setenv("AGENTFORGE_AUTH_SALT", "test-salt")
    get_service.cache_clear()
    get_store.cache_clear()

    service = get_service()

    assert service.execution_mode == "live"
    get_service.cache_clear()
    get_store.cache_clear()


def test_api_execution_mode_override(monkeypatch) -> None:
    monkeypatch.setenv("AGENTFORGE_ENV", "deployed")
    monkeypatch.setenv("AGENTFORGE_STORE", "memory")
    monkeypatch.setenv("AGENTFORGE_EXECUTION_MODE", "synthetic")
    monkeypatch.setenv("AGENTFORGE_OPERATOR_PASSWORD", "test-password")
    monkeypatch.setenv("AGENTFORGE_AUTH_SALT", "test-salt")
    get_service.cache_clear()
    get_store.cache_clear()

    service = get_service()

    assert service.execution_mode == "synthetic"
    get_service.cache_clear()
    get_store.cache_clear()

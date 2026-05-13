from time import monotonic, sleep

from agentforge.main import app, get_service, get_store
from fake_models import FakeChatModel
from fastapi.testclient import TestClient


def test_api_operator_console_and_campaign_start(monkeypatch) -> None:
    monkeypatch.setattr(
        "agentforge.services.campaign.build_chat_model",
        lambda _profile: FakeChatModel(),
    )
    monkeypatch.setenv("AGENTFORGE_ENV", "local")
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

    console = client.get("/api/operator-console", headers=headers).json()
    assert console["presets"]
    assert console["evals"]
    assert console["latest_campaign"]["id"] == latest["id"]


def test_api_uses_deployed_execution_mode(monkeypatch) -> None:
    monkeypatch.setenv("AGENTFORGE_ENV", "deployed")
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
    monkeypatch.setenv("AGENTFORGE_EXECUTION_MODE", "synthetic")
    monkeypatch.setenv("AGENTFORGE_OPERATOR_PASSWORD", "test-password")
    monkeypatch.setenv("AGENTFORGE_AUTH_SALT", "test-salt")
    get_service.cache_clear()
    get_store.cache_clear()

    service = get_service()

    assert service.execution_mode == "synthetic"
    get_service.cache_clear()
    get_store.cache_clear()

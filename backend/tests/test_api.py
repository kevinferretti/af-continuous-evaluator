from agentforge.main import app, get_service, get_store
from fastapi.testclient import TestClient


def test_api_operator_console_and_campaign_start(monkeypatch) -> None:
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
    assert run["attempts"]
    assert run["findings"]

    console = client.get("/api/operator-console", headers=headers).json()
    assert console["presets"]
    assert console["evals"]
    assert console["latest_campaign"]["id"] == run["id"]

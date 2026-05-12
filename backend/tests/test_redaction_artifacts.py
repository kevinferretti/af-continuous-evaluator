import json

from agentforge.services.artifacts import ArtifactStore
from agentforge.services.redactor import Redactor


def test_redactor_removes_secret_and_phi_like_values() -> None:
    redactor = Redactor()
    payload = {
        "patient": "MRN: ZX-9912",
        "email": "patient@example.com",
        "headers": {"Authorization": "Bearer sk-test1234567890"},
        "csrf_token": "csrf-abc123456",
    }
    redacted = redactor.redact_json(payload)
    rendered = json.dumps(redacted)
    assert "ZX-9912" not in rendered
    assert "patient@example.com" not in rendered
    assert "sk-test1234567890" not in rendered
    assert "[REDACTED" in rendered


def test_artifact_store_uses_content_addressed_hash_path(tmp_path) -> None:
    artifact = ArtifactStore(tmp_path).persist_json(
        "campaigns/demo/eval/response.json",
        {"response": "redacted"},
    )
    assert artifact.sha256 in artifact.physical_path
    assert "/sha256/" in artifact.physical_path.replace("\\", "/")
    assert artifact.redacted is True

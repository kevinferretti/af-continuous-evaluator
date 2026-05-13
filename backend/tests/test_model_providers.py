import pytest
from agentforge.config_loader import load_config
from agentforge.model_providers import (
    ModelProviderError,
    build_chat_model,
    resolve_model_profile,
)


def test_openai_model_profile_can_build_chat_model(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    profile = resolve_model_profile(load_config(), "openai-redteam-gpt5-mini-v1")

    model = build_chat_model(profile)

    assert model.model_name == "gpt-5-mini"
    assert model.use_responses_api is True
    assert model.reasoning_effort == "low"
    assert model.request_timeout == 60
    assert model.max_retries == 1


def test_openai_model_profile_requires_configured_key(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    profile = resolve_model_profile(load_config(), "openai-redteam-gpt5-mini-v1")

    with pytest.raises(ModelProviderError, match="OPENAI_API_KEY"):
        build_chat_model(profile)


def test_fallback_profile_registry_is_resolvable() -> None:
    profile = resolve_model_profile(load_config(), "mistral-large-judge-v1")

    assert profile["provider"] == "mistral"
    assert profile["env_key"] == "MISTRAL_API_KEY"

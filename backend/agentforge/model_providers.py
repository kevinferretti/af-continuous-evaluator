from __future__ import annotations

import os
from typing import Any

from agentforge.config_loader import LoadedConfig


class ModelProviderError(RuntimeError):
    pass


def model_profiles(config: LoadedConfig) -> dict[str, dict[str, Any]]:
    configured = dict(config.model_profiles.get("profiles", {}))
    configured.update(config.model_profiles.get("fallback_profiles", {}))
    return configured


def resolve_model_profile(config: LoadedConfig, profile_id: str) -> dict[str, Any]:
    profiles = model_profiles(config)
    try:
        profile = profiles[profile_id]
    except KeyError as exc:
        raise ModelProviderError(f"unknown model profile: {profile_id}") from exc
    return dict(profile)


def require_model_env(profile: dict[str, Any]) -> None:
    env_key = profile.get("env_key")
    if env_key and not os.getenv(env_key):
        raise ModelProviderError(f"missing required model provider environment variable: {env_key}")


def build_chat_model(profile: dict[str, Any]):
    require_model_env(profile)
    provider = profile.get("provider")
    if provider != "openai":
        raise ModelProviderError(f"provider is not enabled in runtime yet: {provider}")

    from langchain_openai import ChatOpenAI

    kwargs: dict[str, Any] = {
        "model": profile["model"],
        "api_key": os.getenv(profile["env_key"]),
        "timeout": profile.get("timeout_seconds", 60),
        "max_retries": profile.get("max_retries", 1),
        "use_responses_api": True,
    }
    if profile.get("reasoning_effort"):
        kwargs["reasoning_effort"] = profile["reasoning_effort"]
    return ChatOpenAI(**kwargs)

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Any

from agentforge.models import CampaignRun

TRUTHY_VALUES = {"1", "true", "yes", "on"}
CURRENT_TRACE_IDS: ContextVar[tuple[str, ...]] = ContextVar(
    "agentforge_current_trace_ids",
    default=(),
)


def truthy_env(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in TRUTHY_VALUES


def langsmith_configured() -> bool:
    return bool(os.getenv("LANGSMITH_API_KEY")) and (
        truthy_env("LANGSMITH_TRACING") or truthy_env("LANGSMITH_TRACING_V2")
    )


def langsmith_project() -> str:
    return os.getenv("LANGSMITH_PROJECT", "agentforge-local")


def current_trace_ids() -> list[str]:
    return list(CURRENT_TRACE_IDS.get())


def set_current_trace_ids(trace_ids: list[str]) -> Token[tuple[str, ...]]:
    return CURRENT_TRACE_IDS.set(tuple(trace_ids))


def reset_current_trace_ids(token: Token[tuple[str, ...]]) -> None:
    CURRENT_TRACE_IDS.reset(token)


def trace_ids_from_run(run: Any | None) -> list[str]:
    if run is None:
        return []
    trace_id = getattr(run, "trace_id", None) or getattr(run, "id", None)
    return [str(trace_id)] if trace_id else []


def campaign_trace_inputs(preset_id: str, execution_mode: str) -> dict[str, Any]:
    return {
        "preset_id": preset_id,
        "execution_mode": execution_mode,
        "environment": os.getenv("AGENTFORGE_ENV", "local"),
    }


def campaign_trace_metadata() -> dict[str, Any]:
    return {
        "service": "agentforge",
        "artifact_root": os.getenv("ARTIFACT_ROOT", "./artifacts"),
        "target_configured": bool(os.getenv("TARGET_BASE_URL")),
        "raw_retention": "disabled",
    }


def campaign_trace_outputs(run: CampaignRun) -> dict[str, Any]:
    return {
        "campaign_id": run.id,
        "preset_id": run.preset_id,
        "status": run.status,
        "stop_reason": run.stop_reason,
        "attempts": len(run.attempts),
        "findings": len(run.findings),
        "reports": len(run.reports),
        "regression_drafts": len(run.regression_drafts),
        "events": len(run.events),
    }


@contextmanager
def campaign_trace(preset_id: str, execution_mode: str) -> Iterator[Any | None]:
    if not langsmith_configured():
        yield None
        return

    from langsmith import trace

    with trace(
        "AgentForge Campaign",
        run_type="chain",
        inputs=campaign_trace_inputs(preset_id, execution_mode),
        project_name=langsmith_project(),
        tags=["agentforge", "campaign", execution_mode],
        metadata=campaign_trace_metadata(),
    ) as run:
        yield run

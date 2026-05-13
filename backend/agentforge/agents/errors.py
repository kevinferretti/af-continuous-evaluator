from __future__ import annotations


class AgentModelExecutionError(RuntimeError):
    pass


def model_error_message(prefix: str, exc: Exception) -> str:
    detail = str(exc).strip()
    if detail:
        return f"{prefix}: {exc.__class__.__name__}: {detail}"
    return f"{prefix}: {exc.__class__.__name__}"

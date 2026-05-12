from __future__ import annotations

import hashlib
import hmac
import os

from fastapi import Header, HTTPException

LOCAL_DEFAULT_PASSWORD = "agentforge-local"


def configured_password() -> str | None:
    password = os.getenv("AGENTFORGE_OPERATOR_PASSWORD")
    if password:
        return password
    if os.getenv("AGENTFORGE_ENV", "local") == "local":
        return LOCAL_DEFAULT_PASSWORD
    return None


def token_for_password(password: str) -> str:
    salt = os.getenv("AGENTFORGE_AUTH_SALT", "agentforge-v1-shared-operator")
    return hmac.new(salt.encode("utf-8"), password.encode("utf-8"), hashlib.sha256).hexdigest()


def authenticate_operator(password: str) -> str:
    expected = configured_password()
    if not expected:
        raise HTTPException(status_code=503, detail="operator login is not configured")
    if not hmac.compare_digest(password, expected):
        raise HTTPException(status_code=401, detail="invalid operator password")
    return token_for_password(expected)


def require_operator(authorization: str | None = Header(default=None)) -> None:
    expected = configured_password()
    if not expected:
        raise HTTPException(status_code=503, detail="operator login is not configured")
    prefix = "Bearer "
    if not authorization or not authorization.startswith(prefix):
        raise HTTPException(status_code=401, detail="operator token required")
    supplied = authorization.removeprefix(prefix).strip()
    if not hmac.compare_digest(supplied, token_for_password(expected)):
        raise HTTPException(status_code=401, detail="invalid operator token")

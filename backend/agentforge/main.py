from __future__ import annotations

import os
from functools import lru_cache

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from agentforge.auth import authenticate_operator, configured_password, require_operator
from agentforge.config_loader import load_config
from agentforge.services.campaign import CampaignService
from agentforge.services.campaign_store import InMemoryCampaignStore


class StartCampaignRequest(BaseModel):
    preset_id: str = "smoke-openemr-v1"


class ReviewFindingRequest(BaseModel):
    approved: bool


class LoginRequest(BaseModel):
    password: str


@lru_cache
def get_store() -> InMemoryCampaignStore:
    return InMemoryCampaignStore()


@lru_cache
def get_service() -> CampaignService:
    config = load_config()
    environment = os.getenv("AGENTFORGE_ENV", "local")
    profile = config.environments.get(environment, config.environments["local"])
    execution_mode = os.getenv(
        "AGENTFORGE_EXECUTION_MODE",
        profile.get("execution_mode", "synthetic"),
    )
    return CampaignService(config, get_store(), execution_mode=execution_mode)


app = FastAPI(title="AgentForge Continuous Evaluator", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "agentforge-api"}


@app.get("/api/auth/status")
def auth_status() -> dict[str, bool | str]:
    return {"configured": configured_password() is not None, "mode": "shared_operator"}


@app.post("/api/auth/login")
def login(request: LoginRequest) -> dict[str, str]:
    return {
        "token": authenticate_operator(request.password),
        "operator_id": "shared-operator",
    }


@app.get("/api/operator-console", dependencies=[Depends(require_operator)])
def operator_console():
    return get_service().get_console_state()


@app.get("/api/evals", dependencies=[Depends(require_operator)])
def list_evals():
    return get_service().config.evals


@app.get("/api/campaign-presets", dependencies=[Depends(require_operator)])
def list_presets():
    return get_service().config.presets


@app.post("/api/campaigns/start", dependencies=[Depends(require_operator)])
def start_campaign(request: StartCampaignRequest):
    try:
        return get_service().run_campaign(request.preset_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/campaigns/latest", dependencies=[Depends(require_operator)])
def latest_campaign():
    latest = get_store().latest()
    if latest is None:
        return get_service().run_campaign()
    return latest


@app.get("/api/findings", dependencies=[Depends(require_operator)])
def list_findings():
    return get_service().get_console_state().findings


@app.post("/api/findings/{finding_id}/review", dependencies=[Depends(require_operator)])
def review_finding(finding_id: str, request: ReviewFindingRequest):
    run = get_store().review_finding(finding_id, request.approved)
    if run is None:
        raise HTTPException(status_code=404, detail="No campaign run exists")
    return run


@app.get("/api/reports", dependencies=[Depends(require_operator)])
def list_reports():
    return get_service().get_console_state().reports


@app.get("/api/regressions", dependencies=[Depends(require_operator)])
def list_regressions():
    return get_service().get_console_state().regression_drafts


@app.get("/api/settings", dependencies=[Depends(require_operator)])
def settings():
    return get_service().get_console_state().settings

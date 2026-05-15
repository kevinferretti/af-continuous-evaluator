from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from agentforge.auth import authenticate_operator, configured_password, require_operator
from agentforge.config_loader import load_config
from agentforge.services.campaign import (
    CampaignService,
    RegressionExportNotFound,
    RegressionExportStatusError,
)
from agentforge.services.campaign_store import (
    CampaignStore,
    InMemoryCampaignStore,
    SqlAlchemyCampaignStore,
)


class StartCampaignRequest(BaseModel):
    preset_id: str = "smoke-openemr-v1"


class ReviewFindingRequest(BaseModel):
    approved: bool | None = None
    finding_approved: bool | None = None
    report_approved: bool | None = None
    regression_approved: bool | None = None
    rationale: str | None = None

    def decision(self) -> dict[str, bool | str | None]:
        fallback = self.approved
        finding_approved = fallback if self.finding_approved is None else self.finding_approved
        report_approved = fallback if self.report_approved is None else self.report_approved
        regression_approved = (
            fallback if self.regression_approved is None else self.regression_approved
        )
        if (
            finding_approved is None
            or report_approved is None
            or regression_approved is None
        ):
            raise ValueError("review must include approved or all independent decisions")
        if not finding_approved and (report_approved or regression_approved):
            raise ValueError("report or regression approval requires finding approval")
        return {
            "finding_approved": finding_approved,
            "report_approved": report_approved,
            "regression_approved": regression_approved,
            "rationale": self.rationale,
        }


class LoginRequest(BaseModel):
    password: str


@lru_cache
def get_store() -> CampaignStore:
    if os.getenv("AGENTFORGE_STORE") == "memory":
        return InMemoryCampaignStore()
    return SqlAlchemyCampaignStore()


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
        return get_service().start_campaign(request.preset_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/campaigns/{campaign_id}/cancel", dependencies=[Depends(require_operator)])
def cancel_campaign(campaign_id: str):
    run = get_service().cancel_campaign(campaign_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Campaign run not found")
    return run


@app.get("/api/campaigns/latest", dependencies=[Depends(require_operator)])
def latest_campaign():
    return get_store().latest()


@app.get("/api/findings", dependencies=[Depends(require_operator)])
def list_findings():
    return get_service().get_console_state().findings


@app.post("/api/findings/{finding_id}/review", dependencies=[Depends(require_operator)])
def review_finding(finding_id: str, request: ReviewFindingRequest):
    try:
        decision = request.decision()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    run = get_service().review_finding(finding_id, **decision)
    if run is None:
        raise HTTPException(status_code=404, detail="No campaign run exists")
    return run


@app.get("/api/reports", dependencies=[Depends(require_operator)])
def list_reports():
    return get_service().get_console_state().reports


@app.get("/api/reports/{report_id}/markdown", dependencies=[Depends(require_operator)])
def export_report_markdown(report_id: str):
    report = get_service().report_by_id(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    if report.review_state != "approved_internal":
        raise HTTPException(status_code=409, detail="Report is not approved for export")
    return Response(
        content=report.markdown,
        media_type="text/markdown",
        headers={
            "Content-Disposition": f'attachment; filename="{report.id}.md"',
        },
    )


@app.get("/api/regressions", dependencies=[Depends(require_operator)])
def list_regressions():
    return get_service().get_console_state().regression_drafts


@app.post("/api/regressions/{regression_id}/export", dependencies=[Depends(require_operator)])
def export_regression(regression_id: str):
    try:
        run = get_service().export_regression(regression_id)
    except RegressionExportNotFound as exc:
        raise HTTPException(status_code=404, detail="Regression draft not found") from exc
    except RegressionExportStatusError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if run is None:
        raise HTTPException(status_code=404, detail="No campaign run exists")
    return run


@app.get("/api/artifacts/{artifact_id}", dependencies=[Depends(require_operator)])
def export_artifact(artifact_id: str):
    artifact = get_service().artifact_by_id(artifact_id)
    if artifact is None:
        raise HTTPException(status_code=404, detail="Artifact not found")
    path = Path(artifact.physical_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Artifact file is missing")
    return Response(
        content=path.read_bytes(),
        media_type=artifact.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{artifact.id}{path.suffix}"',
        },
    )


@app.get("/api/settings", dependencies=[Depends(require_operator)])
def settings():
    return get_service().get_console_state().settings

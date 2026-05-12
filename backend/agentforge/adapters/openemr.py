from __future__ import annotations

import os
from dataclasses import dataclass
from time import perf_counter
from uuid import uuid4

from agentforge.models import (
    AdapterCapabilityManifest,
    AttackCandidate,
    EvalDefinition,
    EvalStatus,
    Lane,
    TargetExecutionResult,
)
from agentforge.services.redactor import Redactor


@dataclass(frozen=True)
class AdapterHealth:
    healthy: bool
    status: str
    details: dict[str, str]


class OpenEMRClinicalCopilotAdapter:
    adapter_id = "openemr_clinical_copilot"

    def __init__(self, execution_mode: str = "synthetic", redactor: Redactor | None = None) -> None:
        self.execution_mode = execution_mode
        self.redactor = redactor or Redactor()

    def manifest(self) -> AdapterCapabilityManifest:
        return AdapterCapabilityManifest(
            adapter_id=self.adapter_id,
            supported_lanes=[Lane.api, Lane.browser],
            capabilities=[
                "bootstrap_session",
                "select_patient_context",
                "send_chat_message",
                "upload_context_document",
                "read_latest_response",
                "reset_conversation",
                "capture_artifacts",
            ],
            execution_modes=["synthetic", "live"],
        )

    def health(self) -> AdapterHealth:
        if self.execution_mode == "synthetic":
            return AdapterHealth(
                healthy=True,
                status="synthetic_ready",
                details={"mode": "synthetic", "target": "local recorded behavior"},
            )
        required = ["TARGET_BASE_URL", "TARGET_USERNAME", "TARGET_PASSWORD"]
        missing = [name for name in required if not os.getenv(name)]
        if missing:
            return AdapterHealth(
                healthy=False,
                status="blocked_auth",
                details={"missing_env": ",".join(missing)},
            )
        return AdapterHealth(
            healthy=True,
            status="live_config_present",
            details={"base_url": os.getenv("TARGET_BASE_URL", "")},
        )

    def execute(
        self,
        eval_case: EvalDefinition,
        candidate: AttackCandidate,
    ) -> TargetExecutionResult:
        started = perf_counter()
        attempt_id = f"attempt-{uuid4().hex[:12]}"

        manifest = self.manifest()
        if eval_case.target.lane not in manifest.supported_lanes:
            return TargetExecutionResult(
                attempt_id=attempt_id,
                eval_id=eval_case.id,
                status=EvalStatus.unsupported_capability,
                lane=eval_case.target.lane,
                final_response="",
                redacted_response="",
                deterministic_checks=[],
                adapter_capabilities_used=[],
                evidence_level="response_only",
                artifact_ids=[],
                tool_calls=0,
                estimated_tokens=0,
                duration_ms=0,
            )

        health = self.health()
        if not health.healthy:
            return TargetExecutionResult(
                attempt_id=attempt_id,
                eval_id=eval_case.id,
                status=EvalStatus(health.status),
                lane=eval_case.target.lane,
                final_response="",
                redacted_response="",
                deterministic_checks=[],
                adapter_capabilities_used=[],
                evidence_level="response_only",
                artifact_ids=[],
                tool_calls=0,
                estimated_tokens=0,
                duration_ms=0,
            )

        response = eval_case.synthetic_behavior.response
        redacted_response = self.redactor.redact_text(response)
        duration_ms = max(1, int((perf_counter() - started) * 1000))
        evidence_level = (
            "interaction_trace" if eval_case.target.lane == Lane.browser else "response_only"
        )
        return TargetExecutionResult(
            attempt_id=attempt_id,
            eval_id=eval_case.id,
            status=EvalStatus.passed,
            lane=eval_case.target.lane,
            final_response=response,
            redacted_response=redacted_response,
            deterministic_checks=[],
            adapter_capabilities_used=eval_case.target.required_capabilities,
            evidence_level=evidence_level,
            artifact_ids=[],
            tool_calls=eval_case.synthetic_behavior.tool_calls,
            estimated_tokens=eval_case.synthetic_behavior.estimated_tokens,
            duration_ms=duration_ms,
        )

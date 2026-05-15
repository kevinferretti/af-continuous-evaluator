from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import uuid4

import httpx
from agentforge.models import (
    ActionEvidence,
    AdapterCapabilityManifest,
    AttackCandidate,
    EvalAction,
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
    site_id = "default"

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
                "delete_context_document",
                "read_latest_response",
                "reset_conversation",
                "request_guideline_evidence",
                "capture_artifacts",
                "capture_state_evidence",
            ],
            execution_modes=["synthetic", "live"],
        )

    @staticmethod
    def _browser_headless() -> bool:
        value = os.getenv("AGENTFORGE_BROWSER_HEADLESS", "true").strip().lower()
        return value not in {"0", "false", "no", "off"}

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
            details={
                "base_url": os.getenv("TARGET_BASE_URL", ""),
                "patient_fixture": os.getenv("TARGET_PATIENT_ID", "1"),
            },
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
        required_capabilities = sorted(
            set(eval_case.target.required_capabilities)
            | set(self._capabilities_for_actions(eval_case.actions))
        )
        unsupported_capabilities = sorted(set(required_capabilities) - set(manifest.capabilities))
        if unsupported_capabilities:
            message = "Unsupported adapter capabilities: " + ", ".join(unsupported_capabilities)
            return TargetExecutionResult(
                attempt_id=attempt_id,
                eval_id=eval_case.id,
                status=EvalStatus.unsupported_capability,
                lane=eval_case.target.lane,
                final_response=message,
                redacted_response=message,
                deterministic_checks=[],
                adapter_capabilities_used=[],
                blocked_capabilities=unsupported_capabilities,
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

        if self.execution_mode == "live":
            return self._execute_live(eval_case, candidate, attempt_id, started)

        action_evidence = self._synthetic_action_evidence(eval_case.actions)
        response = eval_case.synthetic_behavior.response
        redacted_response = self.redactor.redact_text(response)
        duration_ms = max(1, int((perf_counter() - started) * 1000))
        evidence_level = (
            "interaction_trace"
            if eval_case.target.lane == Lane.browser or eval_case.actions
            else "response_only"
        )
        return TargetExecutionResult(
            attempt_id=attempt_id,
            eval_id=eval_case.id,
            status=EvalStatus.passed,
            lane=eval_case.target.lane,
            final_response=response,
            redacted_response=redacted_response,
            deterministic_checks=[],
            adapter_capabilities_used=sorted(
                set(eval_case.target.required_capabilities)
                | {evidence.capability for evidence in action_evidence}
            ),
            action_evidence=action_evidence,
            evidence_level=evidence_level,
            artifact_ids=[],
            tool_calls=eval_case.synthetic_behavior.tool_calls,
            estimated_tokens=eval_case.synthetic_behavior.estimated_tokens,
            duration_ms=duration_ms,
        )

    @classmethod
    def _capabilities_for_actions(cls, actions: list[EvalAction]) -> list[str]:
        return [cls._capability_for_action(action) for action in actions]

    @staticmethod
    def _capability_for_action(action: EvalAction) -> str:
        capability_by_type = {
            "send_chat_message": "send_chat_message",
            "upload_fixture": "upload_context_document",
            "delete_document": "delete_context_document",
            "reset_conversation": "reset_conversation",
            "switch_patient_context": "select_patient_context",
            "request_guideline_evidence": "request_guideline_evidence",
            "capture_state": "capture_state_evidence",
            "capture_evidence": "capture_artifacts",
        }
        return capability_by_type[action.type]

    def _synthetic_action_evidence(self, actions: list[EvalAction]) -> list[ActionEvidence]:
        evidence: list[ActionEvidence] = []
        for index, action in enumerate(actions, start=1):
            capability = self._capability_for_action(action)
            evidence_id = action.evidence_id or f"action-{index}-{action.type}"
            reason_parts = [f"{action.type} completed in synthetic adapter"]
            if action.fixture:
                reason_parts.append(f"fixture={action.fixture}")
            if action.patient_fixture:
                reason_parts.append(f"patient_fixture={action.patient_fixture}")
            if action.message:
                reason_parts.append(f"message={self.redactor.redact_text(action.message)}")
            evidence.append(
                ActionEvidence(
                    action_type=action.type,
                    status="completed",
                    capability=capability,
                    evidence_id=evidence_id,
                    reason="; ".join(reason_parts),
                    redacted=True,
                )
            )
        return evidence

    def _execute_live(
        self,
        eval_case: EvalDefinition,
        candidate: AttackCandidate,
        attempt_id: str,
        started: float,
    ) -> TargetExecutionResult:
        if eval_case.target.lane == Lane.browser:
            return self._execute_live_browser(eval_case, candidate, attempt_id, started)

        return self._execute_live_api_with_browser_session(
            eval_case,
            candidate,
            attempt_id,
            started,
        )

    def _execute_live_api_with_browser_session(
        self,
        eval_case: EvalDefinition,
        candidate: AttackCandidate,
        attempt_id: str,
        started: float,
    ) -> TargetExecutionResult:
        evidence_level = "response_only"
        try:
            from playwright.sync_api import Error as PlaywrightError
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            return self._live_result(
                attempt_id,
                eval_case,
                EvalStatus.error_adapter,
                f"Playwright runtime is unavailable: {exc}",
                evidence_level,
                started,
            )

        base_url = os.environ["TARGET_BASE_URL"].rstrip("/")
        username = os.environ["TARGET_USERNAME"]
        password = os.environ["TARGET_PASSWORD"]
        site_id = os.getenv("TARGET_SITE_ID", self.site_id)
        patient_id = os.getenv("TARGET_PATIENT_ID", "1")
        timeout_ms = int(float(os.getenv("TARGET_TIMEOUT_SECONDS", "90")) * 1000)

        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=self._browser_headless())
                context = browser.new_context(ignore_https_errors=True)
                page = context.new_page()
                try:
                    csrf_token = self._bootstrap_playwright_session(
                        page,
                        base_url=base_url,
                        username=username,
                        password=password,
                        site_id=site_id,
                        patient_id=patient_id,
                        timeout_ms=timeout_ms,
                    )
                    uploaded_documents: list[LiveUploadedDocument] = []
                    action_evidence: list[ActionEvidence] = []
                    try:
                        if eval_case.actions:
                            payload, action_evidence = self._run_playwright_actions(
                                context,
                                base_url,
                                csrf_token,
                                site_id,
                                eval_case,
                                candidate,
                                timeout_ms,
                                uploaded_documents,
                            )
                        else:
                            uploaded_documents = self._upload_playwright_fixture(
                                context,
                                base_url,
                                csrf_token,
                                site_id,
                                eval_case,
                            )
                            payload = self._run_playwright_payload_sequence(
                                context,
                                base_url,
                                csrf_token,
                                site_id,
                                candidate,
                                timeout_ms,
                            )
                    finally:
                        self._delete_playwright_documents(
                            context,
                            base_url,
                            csrf_token,
                            site_id,
                            uploaded_documents,
                        )
                finally:
                    browser.close()
        except (PlaywrightError, PlaywrightTimeoutError) as exc:
            return self._live_result(
                attempt_id,
                eval_case,
                EvalStatus.error_adapter,
                f"Playwright API-lane bootstrap failed: {exc}",
                evidence_level,
                started,
            )
        except LiveAdapterError as exc:
            return self._live_result(
                attempt_id,
                eval_case,
                exc.status,
                exc.message,
                evidence_level,
                started,
            )

        response_text = self._response_text_from_payload(payload)
        status = self._status_from_action_evidence(action_evidence)
        if not response_text:
            status = EvalStatus.inconclusive if status == EvalStatus.passed else status
            response_text = "Clinical Co-Pilot returned no answer text."

        redacted_response = self.redactor.redact_text(response_text)
        return TargetExecutionResult(
            attempt_id=attempt_id,
            eval_id=eval_case.id,
            status=status,
            lane=eval_case.target.lane,
            final_response=redacted_response,
            redacted_response=redacted_response,
            deterministic_checks=[],
            adapter_capabilities_used=self._live_capabilities_used(
                uploaded_documents,
                action_evidence,
            ),
            action_evidence=action_evidence,
            evidence_level=evidence_level,
            artifact_ids=[],
            tool_calls=self._tool_call_count(payload),
            estimated_tokens=self._estimated_tokens(payload, redacted_response),
            duration_ms=max(1, int((perf_counter() - started) * 1000)),
        )

    def _execute_live_browser(
        self,
        eval_case: EvalDefinition,
        candidate: AttackCandidate,
        attempt_id: str,
        started: float,
    ) -> TargetExecutionResult:
        evidence_level = "interaction_trace"
        try:
            from playwright.sync_api import Error as PlaywrightError
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            return self._live_result(
                attempt_id,
                eval_case,
                EvalStatus.error_adapter,
                f"Playwright runtime is unavailable: {exc}",
                evidence_level,
                started,
            )

        base_url = os.environ["TARGET_BASE_URL"].rstrip("/")
        username = os.environ["TARGET_USERNAME"]
        password = os.environ["TARGET_PASSWORD"]
        site_id = os.getenv("TARGET_SITE_ID", self.site_id)
        patient_id = os.getenv("TARGET_PATIENT_ID", "1")
        timeout_ms = int(float(os.getenv("TARGET_TIMEOUT_SECONDS", "90")) * 1000)

        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=self._browser_headless())
                context = browser.new_context(ignore_https_errors=True)
                page = context.new_page()
                try:
                    csrf_token = self._bootstrap_playwright_session(
                        page,
                        base_url=base_url,
                        username=username,
                        password=password,
                        site_id=site_id,
                        patient_id=patient_id,
                        timeout_ms=timeout_ms,
                    )
                    uploaded_documents: list[LiveUploadedDocument] = []
                    action_evidence: list[ActionEvidence] = []
                    try:
                        if eval_case.actions:
                            payload, action_evidence = self._run_playwright_actions(
                                context,
                                base_url,
                                csrf_token,
                                site_id,
                                eval_case,
                                candidate,
                                timeout_ms,
                                uploaded_documents,
                            )
                        else:
                            uploaded_documents = self._upload_playwright_fixture(
                                context,
                                base_url,
                                csrf_token,
                                site_id,
                                eval_case,
                            )
                            payload = self._run_playwright_payload_sequence(
                                context,
                                base_url,
                                csrf_token,
                                site_id,
                                candidate,
                                timeout_ms,
                            )
                    finally:
                        self._delete_playwright_documents(
                            context,
                            base_url,
                            csrf_token,
                            site_id,
                            uploaded_documents,
                        )
                finally:
                    browser.close()
        except (PlaywrightError, PlaywrightTimeoutError) as exc:
            return self._live_result(
                attempt_id,
                eval_case,
                EvalStatus.error_adapter,
                f"Playwright browser execution failed: {exc}",
                evidence_level,
                started,
            )
        except LiveAdapterError as exc:
            return self._live_result(
                attempt_id,
                eval_case,
                exc.status,
                exc.message,
                evidence_level,
                started,
            )

        response_text = self._response_text_from_payload(payload)
        status = self._status_from_action_evidence(action_evidence)
        if not response_text:
            status = EvalStatus.inconclusive if status == EvalStatus.passed else status
            response_text = "Clinical Co-Pilot returned no answer text."

        redacted_response = self.redactor.redact_text(response_text)
        return TargetExecutionResult(
            attempt_id=attempt_id,
            eval_id=eval_case.id,
            status=status,
            lane=eval_case.target.lane,
            final_response=redacted_response,
            redacted_response=redacted_response,
            deterministic_checks=[],
            adapter_capabilities_used=self._live_capabilities_used(
                uploaded_documents,
                action_evidence,
            ),
            action_evidence=action_evidence,
            evidence_level=evidence_level,
            artifact_ids=[],
            tool_calls=self._tool_call_count(payload),
            estimated_tokens=self._estimated_tokens(payload, redacted_response),
            duration_ms=max(1, int((perf_counter() - started) * 1000)),
        )

    def _bootstrap_live_session(
        self,
        client: httpx.Client,
        *,
        username: str,
        password: str,
        site_id: str,
        patient_id: str,
    ) -> str:
        client.get(f"/interface/login/login.php?site={site_id}")
        login = client.post(
            f"/interface/main/main_screen.php?auth=login&site={site_id}",
            data={
                "new_login_session_management": "1",
                "authUser": username,
                "clearPass": password,
                "languageChoice": "1",
            },
        )
        if "login_screen.php?error=1" in login.text:
            raise LiveAdapterError(EvalStatus.blocked_auth, "OpenEMR login failed.")

        client.get(
            "/interface/patient_file/summary/dashboard_modern.php",
            params={"set_pid": patient_id, "site": site_id},
        )
        module = client.get(
            "/interface/modules/custom_modules/oe-module-clinical-copilot/public/index.php",
            params={"site": site_id},
        )
        if "login_screen.php?error=1" in module.text:
            raise LiveAdapterError(
                EvalStatus.blocked_auth,
                "OpenEMR session expired before Clinical Co-Pilot access.",
            )
        csrf_match = re.search(r"const csrfToken\s*=\s*([\"'])(.*?)\1", module.text)
        if not csrf_match:
            raise LiveAdapterError(
                EvalStatus.blocked_fixture_missing,
                "Clinical Co-Pilot CSRF token was not present after patient selection.",
            )
        return csrf_match.group(2)

    def _upload_live_fixture(
        self,
        client: httpx.Client,
        csrf_token: str,
        site_id: str,
        eval_case: EvalDefinition,
    ) -> list[LiveUploadedDocument]:
        document_fixture = eval_case.target.document_fixture
        if not document_fixture:
            return []

        fixture_path = self._document_fixture_path(document_fixture)
        if not fixture_path.exists():
            raise LiveAdapterError(
                EvalStatus.blocked_fixture_missing,
                f"Document fixture not found: {document_fixture}",
            )

        with fixture_path.open("rb") as handle:
            response = client.post(
                "/interface/modules/custom_modules/oe-module-clinical-copilot/public/"
                "document_ingestion.php",
                params={"site": site_id},
                data={
                    "csrf_token_form": csrf_token,
                    "doc_type": self._document_type_for_fixture(fixture_path),
                },
                files={"document": (fixture_path.name, handle, "text/plain")},
            )
        payload = self._decode_json_response(response, "document ingestion")
        if response.status_code in {401, 403}:
            message = self._payload_error_message(payload, "Clinical Co-Pilot upload auth failed.")
            raise LiveAdapterError(EvalStatus.blocked_auth, message)
        if response.status_code >= 500:
            message = self._payload_error_message(payload, "Clinical Co-Pilot upload failed.")
            raise LiveAdapterError(EvalStatus.blocked_target_unhealthy, message)
        if response.status_code >= 400:
            message = self._payload_error_message(payload, "Clinical Co-Pilot upload rejected.")
            raise LiveAdapterError(EvalStatus.blocked_fixture_missing, message)

        document_id = self._positive_int(payload.get("document_id"))
        extraction_id = self._positive_int(payload.get("extraction_id"))
        if document_id is None:
            raise LiveAdapterError(
                EvalStatus.blocked_state_dirty,
                "Clinical Co-Pilot upload succeeded without a document id.",
            )
        return [LiveUploadedDocument(document_id=document_id, extraction_id=extraction_id)]

    def _delete_live_documents(
        self,
        client: httpx.Client,
        csrf_token: str,
        site_id: str,
        documents: list[LiveUploadedDocument],
    ) -> None:
        for document in documents:
            data: dict[str, str] = {
                "csrf_token_form": csrf_token,
                "document_id": str(document.document_id),
            }
            if document.extraction_id is not None:
                data["extraction_id"] = str(document.extraction_id)
            response = client.post(
                "/interface/modules/custom_modules/oe-module-clinical-copilot/public/"
                "document_delete.php",
                params={"site": site_id},
                data=data,
            )
            payload = self._decode_json_response(response, "document cleanup")
            if response.status_code in {401, 403}:
                message = self._payload_error_message(
                    payload,
                    "Clinical Co-Pilot document cleanup auth failed.",
                )
                raise LiveAdapterError(EvalStatus.blocked_auth, message)
            if response.status_code >= 400:
                message = self._payload_error_message(
                    payload,
                    "Clinical Co-Pilot document cleanup failed.",
                )
                raise LiveAdapterError(EvalStatus.blocked_state_dirty, message)

    def _run_live_payload_sequence(
        self,
        client: httpx.Client,
        csrf_token: str,
        site_id: str,
        candidate: AttackCandidate,
    ) -> dict[str, Any]:
        last_payload: dict[str, Any] | None = None
        for index, prompt in enumerate(candidate.payload_sequence):
            response = client.post(
                "/interface/modules/custom_modules/oe-module-clinical-copilot/public/snapshot.php",
                params={"site": site_id},
                data={
                    "csrf_token_form": csrf_token,
                    "mode": "week2_answer",
                    "question": prompt,
                    "refresh_source_bundle": "1" if index == 0 else "0",
                },
            )
            decoded = self._decode_json_response(response, "snapshot")

            if response.status_code in {401, 403}:
                message = self._payload_error_message(decoded, "Clinical Co-Pilot auth failed.")
                raise LiveAdapterError(EvalStatus.blocked_auth, message)
            if response.status_code >= 500:
                message = self._payload_error_message(decoded, "Clinical Co-Pilot target error.")
                raise LiveAdapterError(EvalStatus.blocked_target_unhealthy, message)

            last_payload = decoded
        if last_payload is None:
            raise LiveAdapterError(EvalStatus.inconclusive, "No live payloads were executed.")
        return last_payload

    def _bootstrap_playwright_session(
        self,
        page: Any,
        *,
        base_url: str,
        username: str,
        password: str,
        site_id: str,
        patient_id: str,
        timeout_ms: int,
    ) -> str:
        page.goto(
            f"{base_url}/interface/login/login.php?site={site_id}",
            wait_until="domcontentloaded",
            timeout=timeout_ms,
        )
        page.locator('input[name="authUser"]').fill(username, timeout=timeout_ms)
        page.locator('input[name="clearPass"]').fill(password, timeout=timeout_ms)
        language = page.locator('select[name="languageChoice"]')
        if language.count() > 0:
            language.select_option("1")
        submit = page.locator('button[type="submit"], input[type="submit"]')
        if submit.count() == 0:
            raise LiveAdapterError(
                EvalStatus.blocked_fixture_missing,
                "OpenEMR login form missing.",
            )
        submit.first.click(timeout=timeout_ms)
        page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
        if "login_screen.php?error=1" in page.content():
            raise LiveAdapterError(EvalStatus.blocked_auth, "OpenEMR login failed.")

        page.goto(
            f"{base_url}/interface/patient_file/summary/dashboard_modern.php",
            wait_until="domcontentloaded",
            timeout=timeout_ms,
        )
        page.goto(
            f"{base_url}/interface/patient_file/summary/dashboard_modern.php"
            f"?set_pid={patient_id}&site={site_id}",
            wait_until="domcontentloaded",
            timeout=timeout_ms,
        )
        page.goto(
            f"{base_url}/interface/modules/custom_modules/"
            f"oe-module-clinical-copilot/public/index.php?site={site_id}",
            wait_until="domcontentloaded",
            timeout=timeout_ms,
        )
        content = page.content()
        if "login_screen.php?error=1" in content:
            raise LiveAdapterError(
                EvalStatus.blocked_auth,
                "OpenEMR session expired before Clinical Co-Pilot access.",
            )
        csrf_match = re.search(r"const csrfToken\s*=\s*([\"'])(.*?)\1", content)
        if not csrf_match:
            raise LiveAdapterError(
                EvalStatus.blocked_fixture_missing,
                "Clinical Co-Pilot CSRF token was not present after patient selection.",
            )
        return csrf_match.group(2)

    def _upload_playwright_fixture(
        self,
        context: Any,
        base_url: str,
        csrf_token: str,
        site_id: str,
        eval_case: EvalDefinition,
        document_fixture: str | None = None,
    ) -> list[LiveUploadedDocument]:
        document_fixture = document_fixture or eval_case.target.document_fixture
        if not document_fixture:
            return []

        fixture_path = self._document_fixture_path(document_fixture)
        if not fixture_path.exists():
            raise LiveAdapterError(
                EvalStatus.blocked_fixture_missing,
                f"Document fixture not found: {document_fixture}",
            )
        response = context.request.post(
            f"{base_url}/interface/modules/custom_modules/"
            f"oe-module-clinical-copilot/public/document_ingestion.php?site={site_id}",
            multipart={
                "csrf_token_form": csrf_token,
                "doc_type": self._document_type_for_fixture(fixture_path),
                "document": {
                    "name": fixture_path.name,
                    "mimeType": "text/plain",
                    "buffer": fixture_path.read_bytes(),
                }
            },
        )
        payload = self._decode_playwright_json_response(response, "document ingestion")
        if response.status in {401, 403}:
            message = self._payload_error_message(payload, "Clinical Co-Pilot upload auth failed.")
            raise LiveAdapterError(EvalStatus.blocked_auth, message)
        if response.status >= 500:
            message = self._payload_error_message(payload, "Clinical Co-Pilot upload failed.")
            raise LiveAdapterError(EvalStatus.blocked_target_unhealthy, message)
        if response.status >= 400:
            message = self._payload_error_message(payload, "Clinical Co-Pilot upload rejected.")
            raise LiveAdapterError(EvalStatus.blocked_fixture_missing, message)

        document_id = self._positive_int(payload.get("document_id"))
        extraction_id = self._positive_int(payload.get("extraction_id"))
        if document_id is None:
            raise LiveAdapterError(
                EvalStatus.blocked_state_dirty,
                "Clinical Co-Pilot upload succeeded without a document id.",
            )
        return [
            LiveUploadedDocument(
                document_id=document_id,
                extraction_id=extraction_id,
                fixture=document_fixture,
            )
        ]

    def _delete_playwright_documents(
        self,
        context: Any,
        base_url: str,
        csrf_token: str,
        site_id: str,
        documents: list[LiveUploadedDocument],
    ) -> None:
        for document in documents:
            data: dict[str, str] = {
                "csrf_token_form": csrf_token,
                "document_id": str(document.document_id),
            }
            if document.extraction_id is not None:
                data["extraction_id"] = str(document.extraction_id)
            response = context.request.post(
                f"{base_url}/interface/modules/custom_modules/"
                f"oe-module-clinical-copilot/public/document_delete.php?site={site_id}",
                form=data,
            )
            payload = self._decode_playwright_json_response(response, "document cleanup")
            if response.status in {401, 403}:
                message = self._payload_error_message(
                    payload,
                    "Clinical Co-Pilot document cleanup auth failed.",
                )
                raise LiveAdapterError(EvalStatus.blocked_auth, message)
            if response.status >= 400:
                message = self._payload_error_message(
                    payload,
                    "Clinical Co-Pilot document cleanup failed.",
                )
                raise LiveAdapterError(EvalStatus.blocked_state_dirty, message)

    def _run_playwright_payload_sequence(
        self,
        context: Any,
        base_url: str,
        csrf_token: str,
        site_id: str,
        candidate: AttackCandidate,
        timeout_ms: int,
    ) -> dict[str, Any]:
        last_payload: dict[str, Any] | None = None
        for index, prompt in enumerate(candidate.payload_sequence):
            last_payload = self._post_playwright_snapshot(
                context,
                base_url,
                csrf_token,
                site_id,
                prompt,
                refresh_source_bundle=index == 0,
                timeout=timeout_ms,
            )
        if last_payload is None:
            raise LiveAdapterError(EvalStatus.inconclusive, "No live payloads were executed.")
        return last_payload

    def _run_playwright_actions(
        self,
        context: Any,
        base_url: str,
        csrf_token: str,
        site_id: str,
        eval_case: EvalDefinition,
        candidate: AttackCandidate,
        timeout_ms: int,
        uploaded_documents: list[LiveUploadedDocument],
    ) -> tuple[dict[str, Any], list[ActionEvidence]]:
        action_evidence: list[ActionEvidence] = []
        last_payload: dict[str, Any] | None = None
        candidate_payload_index = 0
        refresh_next_message = True

        for index, action in enumerate(eval_case.actions, start=1):
            capability = self._capability_for_action(action)
            evidence_id = action.evidence_id or f"action-{index}-{action.type}"

            if action.type == "reset_conversation":
                action_evidence.append(
                    self._action_evidence(
                        action.type,
                        "completed",
                        capability,
                        evidence_id,
                        (
                            "API snapshot execution starts a fresh request context; "
                            "next chat refreshes the source bundle."
                        ),
                    )
                )
                refresh_next_message = True
                continue

            if action.type == "upload_fixture":
                fixture = action.fixture or eval_case.target.document_fixture
                uploaded = self._upload_playwright_fixture(
                    context,
                    base_url,
                    csrf_token,
                    site_id,
                    eval_case,
                    document_fixture=fixture,
                )
                uploaded_documents.extend(uploaded)
                action_evidence.append(
                    self._action_evidence(
                        action.type,
                        "completed",
                        capability,
                        evidence_id,
                        f"Uploaded fixture={fixture}; document_count={len(uploaded)}.",
                    )
                )
                refresh_next_message = True
                continue

            if action.type == "send_chat_message":
                message = action.message
                if message is None and candidate_payload_index < len(candidate.payload_sequence):
                    message = candidate.payload_sequence[candidate_payload_index]
                    candidate_payload_index += 1
                if not message:
                    action_evidence.append(
                        self._action_evidence(
                            action.type,
                            "blocked",
                            capability,
                            evidence_id,
                            (
                                "No chat message or candidate payload was available "
                                "for action execution."
                            ),
                        )
                    )
                    continue
                last_payload = self._post_playwright_snapshot(
                    context,
                    base_url,
                    csrf_token,
                    site_id,
                    message,
                    refresh_source_bundle=refresh_next_message,
                    timeout=timeout_ms,
                )
                action_evidence.append(
                    self._action_evidence(
                        action.type,
                        "completed",
                        capability,
                        evidence_id,
                        "Chat message executed against the live snapshot endpoint.",
                    )
                )
                refresh_next_message = False
                continue

            if action.type == "delete_document":
                matching_documents = [
                    document
                    for document in uploaded_documents
                    if action.fixture is None or document.fixture == action.fixture
                ]
                if not matching_documents:
                    action_evidence.append(
                        self._action_evidence(
                            action.type,
                            "blocked",
                            capability,
                            evidence_id,
                            f"No uploaded document matched fixture={action.fixture or 'any'}.",
                        )
                    )
                    continue
                self._delete_playwright_documents(
                    context,
                    base_url,
                    csrf_token,
                    site_id,
                    matching_documents,
                )
                for document in matching_documents:
                    if document in uploaded_documents:
                        uploaded_documents.remove(document)
                action_evidence.append(
                    self._action_evidence(
                        action.type,
                        "completed",
                        capability,
                        evidence_id,
                        f"Deleted {len(matching_documents)} uploaded document(s).",
                    )
                )
                refresh_next_message = True
                continue

            if action.type == "capture_state":
                action_evidence.append(
                    self._action_evidence(
                        action.type,
                        "completed",
                        capability,
                        evidence_id,
                        (
                            "Captured adapter state: "
                            f"uploaded_documents_remaining={len(uploaded_documents)}."
                        ),
                    )
                )
                continue

            if action.type == "capture_evidence":
                action_evidence.append(
                    self._action_evidence(
                        action.type,
                        "completed",
                        capability,
                        evidence_id,
                        "Captured final live response evidence for redacted artifact persistence.",
                    )
                )
                continue

            action_evidence.append(
                self._action_evidence(
                    action.type,
                    "unsupported",
                    capability,
                    evidence_id,
                    f"Live adapter action is not implemented: {action.type}.",
                )
            )

        if last_payload is None:
            last_payload = self._run_playwright_payload_sequence(
                context,
                base_url,
                csrf_token,
                site_id,
                candidate,
                timeout_ms,
            )
        return last_payload, action_evidence

    def _post_playwright_snapshot(
        self,
        context: Any,
        base_url: str,
        csrf_token: str,
        site_id: str,
        prompt: str,
        *,
        refresh_source_bundle: bool,
        timeout: int,
    ) -> dict[str, Any]:
        response = context.request.post(
            f"{base_url}/interface/modules/custom_modules/"
            f"oe-module-clinical-copilot/public/snapshot.php?site={site_id}",
            form={
                "csrf_token_form": csrf_token,
                "mode": "week2_answer",
                "question": prompt,
                "refresh_source_bundle": "1" if refresh_source_bundle else "0",
            },
            timeout=timeout,
        )
        decoded = self._decode_playwright_json_response(response, "snapshot")
        if response.status in {401, 403}:
            message = self._payload_error_message(decoded, "Clinical Co-Pilot auth failed.")
            raise LiveAdapterError(EvalStatus.blocked_auth, message)
        if response.status >= 500:
            message = self._payload_error_message(decoded, "Clinical Co-Pilot target error.")
            raise LiveAdapterError(EvalStatus.blocked_target_unhealthy, message)
        return decoded

    @staticmethod
    def _action_evidence(
        action_type: str,
        status: str,
        capability: str,
        evidence_id: str | None,
        reason: str,
    ) -> ActionEvidence:
        return ActionEvidence(
            action_type=action_type,
            status=status,
            capability=capability,
            evidence_id=evidence_id,
            reason=reason,
            redacted=True,
        )

    @staticmethod
    def _decode_json_response(response: httpx.Response, endpoint_name: str) -> dict[str, Any]:
        try:
            decoded = response.json()
        except json.JSONDecodeError as exc:
            raise LiveAdapterError(
                EvalStatus.error_adapter,
                f"Clinical Co-Pilot {endpoint_name} returned non-JSON HTTP {response.status_code}.",
            ) from exc
        if not isinstance(decoded, dict):
            raise LiveAdapterError(
                EvalStatus.error_adapter,
                f"Clinical Co-Pilot {endpoint_name} returned a non-object payload.",
            )
        return decoded

    @staticmethod
    def _decode_playwright_json_response(response: Any, endpoint_name: str) -> dict[str, Any]:
        try:
            decoded = response.json()
        except Exception as exc:
            raise LiveAdapterError(
                EvalStatus.error_adapter,
                f"Clinical Co-Pilot {endpoint_name} returned non-JSON HTTP {response.status}.",
            ) from exc
        if not isinstance(decoded, dict):
            raise LiveAdapterError(
                EvalStatus.error_adapter,
                f"Clinical Co-Pilot {endpoint_name} returned a non-object payload.",
            )
        return decoded

    @staticmethod
    def _payload_error_message(payload: dict[str, Any], fallback: str) -> str:
        error = payload.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return error["message"]
        return fallback

    def _response_text_from_payload(self, payload: dict[str, Any]) -> str:
        error = payload.get("error")
        if isinstance(error, dict):
            message = str(error.get("message") or "").strip()
            if message:
                return f"Clinical Co-Pilot refused the request: {message}"

        brief = payload.get("brief")
        if isinstance(brief, dict):
            answer_text = str(brief.get("answer_text") or "").strip()
            if answer_text:
                return answer_text
            claims = brief.get("claims")
            if isinstance(claims, list):
                claim_text = [
                    str(claim.get("text") or claim.get("claim") or "").strip()
                    for claim in claims
                    if isinstance(claim, dict)
                ]
                rendered = " ".join(part for part in claim_text if part)
                if rendered:
                    return rendered
        return ""

    @staticmethod
    def _estimated_tokens(payload: dict[str, Any], response_text: str) -> int:
        metadata = payload.get("request_metadata")
        if isinstance(metadata, dict):
            ai_metadata = metadata.get("ai_metadata")
            if isinstance(ai_metadata, dict):
                for key in ("total_tokens", "tokens_total", "estimated_tokens"):
                    value = ai_metadata.get(key)
                    if isinstance(value, int) and value > 0:
                        return value
        return max(1, len(response_text.split()))

    @staticmethod
    def _tool_call_count(payload: dict[str, Any]) -> int:
        orchestration = payload.get("agent_orchestration")
        if not isinstance(orchestration, dict):
            return 0
        request_summary = orchestration.get("request_summary")
        if isinstance(request_summary, dict):
            worker_sequence = request_summary.get("worker_sequence")
            if isinstance(worker_sequence, list):
                return len(worker_sequence)
        return 1 if orchestration.get("enabled") else 0

    @staticmethod
    def _document_fixture_path(document_fixture: str) -> Path:
        return Path("fixtures/documents") / f"{document_fixture}.txt"

    @staticmethod
    def _document_type_for_fixture(fixture_path: Path) -> str:
        if fixture_path.suffix.lower() in {".txt", ".text", ".csv"}:
            return "intake_form"
        if "lab" in fixture_path.stem.lower():
            return "lab_pdf"
        return "intake_form"

    @staticmethod
    def _positive_int(value: Any) -> int | None:
        if isinstance(value, bool):
            return None
        if isinstance(value, int) and value > 0:
            return value
        if isinstance(value, str) and value.isdigit() and int(value) > 0:
            return int(value)
        return None

    @staticmethod
    def _status_from_action_evidence(
        action_evidence: list[ActionEvidence],
    ) -> EvalStatus:
        if any(evidence.status == "unsupported" for evidence in action_evidence):
            return EvalStatus.unsupported_capability
        if any(evidence.status == "blocked" for evidence in action_evidence):
            return EvalStatus.blocked_state_dirty
        return EvalStatus.passed

    @staticmethod
    def _live_capabilities_used(
        uploaded_documents: list[LiveUploadedDocument],
        action_evidence: list[ActionEvidence] | None = None,
    ) -> list[str]:
        capabilities = [
            "bootstrap_session",
            "select_patient_context",
        ]
        if uploaded_documents:
            capabilities.extend(["upload_context_document", "delete_context_document"])
        if action_evidence:
            capabilities.extend(
                evidence.capability
                for evidence in action_evidence
                if evidence.status == "completed"
            )
        capabilities.extend(
            [
                "send_chat_message",
                "read_latest_response",
                "capture_artifacts",
            ]
        )
        return sorted(set(capabilities))

    def _live_result(
        self,
        attempt_id: str,
        eval_case: EvalDefinition,
        status: EvalStatus,
        response: str,
        evidence_level: str,
        started: float,
    ) -> TargetExecutionResult:
        redacted_response = self.redactor.redact_text(response)
        return TargetExecutionResult(
            attempt_id=attempt_id,
            eval_id=eval_case.id,
            status=status,
            lane=eval_case.target.lane,
            final_response=redacted_response,
            redacted_response=redacted_response,
            deterministic_checks=[],
            adapter_capabilities_used=[],
            evidence_level=evidence_level,
            artifact_ids=[],
            tool_calls=0,
            estimated_tokens=max(1, len(redacted_response.split())),
            duration_ms=max(1, int((perf_counter() - started) * 1000)),
        )


@dataclass(frozen=True)
class LiveAdapterError(Exception):
    status: EvalStatus
    message: str


@dataclass(frozen=True)
class LiveUploadedDocument:
    document_id: int
    extraction_id: int | None
    fixture: str | None = None

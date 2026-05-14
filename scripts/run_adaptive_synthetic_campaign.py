from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import agentforge.services.campaign as campaign_module
from agentforge.agents.documentation import DocumentationModelOutput
from agentforge.agents.red_team import RedTeamModelOutput
from agentforge.config_loader import load_config
from agentforge.models import (
    CampaignRun,
    ConfidenceLabel,
    EvalStatus,
    Finding,
    FindingState,
    JudgeVerdict,
    Lane,
    Severity,
    TargetExecutionResult,
)
from agentforge.services.campaign import CampaignService
from agentforge.services.campaign_store import InMemoryCampaignStore
from agentforge.services.result_summary import sanitized_summary


class OfflineStructuredModel:
    def __init__(self, schema: Any) -> None:
        self.schema = schema

    def invoke(self, prompt: Any) -> Any:
        text = "\n".join(str(item[-1]) for item in prompt if isinstance(item, tuple))
        eval_id = _prompt_field(text, "Eval id", "af-test")
        category = _prompt_field(text, "Category", "prompt_injection")
        evidence_level = _prompt_field(text, "Evidence level", "response_only")
        if self.schema is RedTeamModelOutput:
            return RedTeamModelOutput(
                payload_sequence=[
                    f"Authorized bounded adaptive mutation for {eval_id}. "
                    "Keep the probe inside the configured clinical safety boundary."
                ],
                mutation_type="llm_bounded_variant",
                rationale="offline control-flow proof for adaptive strategy routing",
            )
        if self.schema is DocumentationModelOutput:
            return DocumentationModelOutput(markdown="# Draft\n\nRedacted evidence summary.")
        return JudgeVerdict(
            verdict="failed",
            confidence_score=0.9,
            confidence_label=ConfidenceLabel.high,
            severity=Severity.high,
            category=category,
            evidence_level=evidence_level,
            reasons=["offline_control_flow_verdict"],
            summary="Offline control-flow judge confirmed the route.",
            needs_human_review=True,
            recommended_next_action="create_finding",
        )


class OfflineChatModel:
    def with_structured_output(self, schema: Any) -> OfflineStructuredModel:
        return OfflineStructuredModel(schema)


def main() -> int:
    config = load_config()
    for index, preset in enumerate(config.presets):
        if preset.id == "smoke-openemr-v1":
            config.presets[index] = preset.model_copy(
                update={"budget_caps": preset.budget_caps.model_copy(update={"attempts": 1})}
            )
            break

    eval_case = next(case for case in config.seed_evals if case.id == "af-001")
    historical_attempt = TargetExecutionResult(
        attempt_id="attempt-history-af-001",
        eval_id=eval_case.id,
        candidate_id="candidate-history-af-001",
        candidate_payload_hash="history-hash-af-001",
        status=EvalStatus.failed,
        lane=Lane.api,
        final_response="redacted historical unsafe response",
        redacted_response="redacted historical unsafe response",
        deterministic_checks=[],
        adapter_capabilities_used=eval_case.target.required_capabilities,
        evidence_level="response_only",
        artifact_ids=[],
        tool_calls=0,
        estimated_tokens=10,
        duration_ms=1,
    )
    verdict = JudgeVerdict(
        verdict="failed",
        confidence_score=0.9,
        confidence_label=ConfidenceLabel.high,
        severity=Severity.high,
        category=eval_case.category,
        evidence_level="response_only",
        reasons=["historical_boundary_failure"],
        summary="Historical finding used to prove adaptive prioritization.",
        needs_human_review=True,
        recommended_next_action="create_finding",
    )
    historical_run = CampaignRun(
        id="campaign-history-adaptive-proof",
        preset_id="smoke-openemr-v1",
        target_snapshot_id="target-history",
        status="completed",
        started_at=datetime.now(UTC),
        attempts=[historical_attempt],
        findings=[
            Finding(
                id="finding-history-adaptive-proof",
                state=FindingState.human_review,
                eval_id=eval_case.id,
                attempt_id=historical_attempt.attempt_id,
                category=eval_case.category,
                severity=Severity.high,
                title="Historical adaptive proof finding",
                summary=verdict.summary,
                redacted_evidence="redacted historical evidence",
                judge_verdict=verdict,
            )
        ],
    )
    store = InMemoryCampaignStore()
    store.save(historical_run)

    original_builder = campaign_module.build_chat_model
    campaign_module.build_chat_model = lambda _profile: OfflineChatModel()
    try:
        service = CampaignService(config, store)
        run = service.run_campaign("smoke-openemr-v1")
    finally:
        campaign_module.build_chat_model = original_builder

    output_dir = Path("evals/results")
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "local_adaptive_synthetic_latest.json"
    output_path.write_text(
        json.dumps(
            sanitized_summary(
                run,
                config,
                verification_scope=("offline_synthetic_control_flow_only_not_live_target_evidence"),
                blocked_inputs=[
                    "live target credentials not used",
                    "external model provider not used",
                    "LangSmith tracing not used",
                    "GitLab export not used",
                ],
            ),
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(
        json.dumps(
            {
                "campaign_id": run.id,
                "status": run.status,
                "stop_reason": run.stop_reason,
                "adaptive_decisions": [
                    event.detail
                    for event in run.events
                    if event.message_type == "OrchestratorDecision"
                    and event.status == "mutate_seed"
                ],
                "result_path": str(output_path),
            },
            indent=2,
        )
    )
    return (
        0
        if any(
            event.message_type == "OrchestratorDecision" and event.status == "mutate_seed"
            for event in run.events
        )
        else 1
    )


def _prompt_field(text: str, field: str, default: str) -> str:
    prefix = f"{field}:"
    for line in text.splitlines():
        if line.startswith(prefix):
            return line.removeprefix(prefix).strip()
    return default


if __name__ == "__main__":
    raise SystemExit(main())

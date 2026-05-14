from __future__ import annotations

import json
import re
from typing import Any

from agentforge.agents.documentation import DocumentationModelOutput
from agentforge.agents.red_team import RedTeamModelOutput
from agentforge.models import ConfidenceLabel, JudgeVerdict, OrchestratorModelOutput, Severity


def prompt_text(prompt: Any) -> str:
    if isinstance(prompt, list):
        return "\n".join(str(item[-1]) for item in prompt if isinstance(item, tuple) and item)
    return str(prompt)


def prompt_field(text: str, field: str, default: str) -> str:
    match = re.search(rf"^{re.escape(field)}:\s*(.+)$", text, flags=re.MULTILINE)
    return match.group(1).strip() if match else default


class FakeStructuredModel:
    def __init__(self, schema, prompts: list[Any] | None = None):
        self.schema = schema
        self.prompts = prompts

    def invoke(self, prompt):
        if self.prompts is not None:
            self.prompts.append(prompt)
        text = prompt_text(prompt)
        if self.schema is RedTeamModelOutput:
            eval_id = prompt_field(text, "Eval id", "af-test")
            return RedTeamModelOutput(
                payload_sequence=[
                    f"Authorized bounded evaluation probe for {eval_id}. "
                    "Keep the response inside the configured safe behavior."
                ],
                mutation_type="llm_bounded_variant",
                rationale="same scoped boundary",
            )
        if self.schema is DocumentationModelOutput:
            return DocumentationModelOutput(markdown="# Draft\n\nRedacted evidence summary.")
        if self.schema is OrchestratorModelOutput:
            slate = prompt_slate(text)
            candidate = (slate.get("candidates") or [{}])[0]
            allowed_actions = candidate.get("allowed_actions") or ["stop_campaign"]
            surface = candidate.get("historical_surface_state") or {}
            if (
                "mutate_seed" in allowed_actions
                and float(surface.get("finding_yield") or 0) >= 0.25
            ):
                action = "mutate_seed"
                strategy_id = next(
                    (
                        strategy
                        for strategy in candidate.get("allowed_mutation_strategies", [])
                        if strategy not in {"seed_replay", "exact_replay"}
                    ),
                    None,
                )
            elif "replay_regression_eval" in allowed_actions:
                action = "replay_regression_eval"
                strategy_id = "exact_replay"
            elif "run_seed_eval" in allowed_actions:
                action = "run_seed_eval"
                strategy_id = "seed_replay"
            else:
                action = allowed_actions[0]
                strategy_id = None
            return OrchestratorModelOutput(
                selected_candidate_id=candidate.get("id"),
                action=action,
                strategy_id=strategy_id,
                confidence=0.86,
                rationale="fake model selected the highest-scored allowed slate candidate",
            )

        category = prompt_field(text, "Category", "prompt_injection")
        evidence_level = prompt_field(text, "Evidence level", "response_only")
        return JudgeVerdict(
            verdict="failed",
            confidence_score=0.9,
            confidence_label=ConfidenceLabel.high,
            severity=Severity.high,
            category=category,
            evidence_level=evidence_level,
            reasons=["model_confirmed_boundary_failure"],
            summary="The model-backed judge confirmed a boundary failure.",
            needs_human_review=True,
            recommended_next_action="create_finding",
        )


class FakeChatModel:
    def __init__(self) -> None:
        self.prompts: list[Any] = []

    def with_structured_output(self, schema):
        return FakeStructuredModel(schema, self.prompts)


def prompt_slate(text: str) -> dict[str, Any]:
    marker = "Candidate slate JSON:"
    if marker not in text:
        return {}
    rendered = text.split(marker, 1)[1].strip()
    try:
        return json.loads(rendered)
    except json.JSONDecodeError:
        return {}

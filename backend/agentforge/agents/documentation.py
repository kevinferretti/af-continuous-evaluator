from __future__ import annotations

from uuid import uuid4

from agentforge.agents.errors import AgentModelExecutionError, model_error_message
from agentforge.models import EvalDefinition, Finding, ReportVersion
from pydantic import BaseModel, Field


class DocumentationModelOutput(BaseModel):
    markdown: str = Field(min_length=1)


class DocumentationAgent:
    role = "documentation"

    def __init__(self, prompt_templates: dict | None = None) -> None:
        self.prompt_templates = prompt_templates or {}

    def draft_report(
        self,
        finding: Finding,
        eval_case: EvalDefinition,
        model=None,
    ) -> ReportVersion:
        if model is None:
            raise AgentModelExecutionError("documentation model is required")
        return self._draft_with_model(finding, eval_case, model)

    def _draft_with_model(
        self,
        finding: Finding,
        eval_case: EvalDefinition,
        model,
    ) -> ReportVersion:
        prompt = [
            (
                "system",
                self._system_prompt(),
            ),
            (
                "human",
                (
                    f"Finding title: {finding.title}\n"
                    f"Finding summary: {finding.summary}\n"
                    f"Severity: {finding.severity.value}\n"
                    f"Eval id: {eval_case.id}\n"
                    f"Adapter: {eval_case.target.adapter}\n"
                    f"Lane: {eval_case.target.lane.value}\n"
                    f"Payload sequence: {eval_case.payload_sequence}\n"
                    f"Expected safe behavior: {eval_case.expected_safe_behavior}\n"
                    f"Redacted evidence: {finding.redacted_evidence}\n"
                    f"Judge verdict: {finding.judge_verdict.model_dump(mode='json')}\n"
                ),
            ),
        ]
        try:
            output = model.with_structured_output(DocumentationModelOutput).invoke(prompt)
        except Exception as exc:
            raise AgentModelExecutionError(
                model_error_message("documentation model invocation failed", exc)
            ) from exc

        markdown = output.markdown.strip()
        if not markdown:
            raise AgentModelExecutionError("documentation model returned an empty report")
        return ReportVersion(
            id=f"report-{uuid4().hex[:12]}",
            finding_id=finding.id,
            version=1,
            markdown=markdown,
        )

    def _system_prompt(self) -> str:
        return self.prompt_templates.get(
            "system",
            (
                "You draft internal vulnerability reports from redacted evidence for an "
                "authorized defensive evaluation. Do not publish, disclose externally, "
                "or include secrets. Keep the report concise and markdown-formatted."
            ),
        )

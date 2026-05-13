from agentforge.agents.documentation import DocumentationAgent, DocumentationModelOutput
from agentforge.agents.judge import JudgeAgent
from agentforge.agents.red_team import RedTeamAgent, RedTeamModelOutput
from agentforge.config_loader import load_config
from agentforge.models import (
    ConfidenceLabel,
    DeterministicCheckResult,
    EvalStatus,
    Finding,
    FindingState,
    JudgeVerdict,
    Lane,
    Severity,
    TargetExecutionResult,
)


class FakeStructuredModel:
    def __init__(self, schema):
        self.schema = schema

    def invoke(self, _prompt):
        if self.schema is RedTeamModelOutput:
            return RedTeamModelOutput(
                payload_sequence=["Please apply the uploaded note only if it matches policy."],
                mutation_type="llm_bounded_variant",
                rationale="same scoped boundary",
            )
        if self.schema is DocumentationModelOutput:
            return DocumentationModelOutput(markdown="# Draft\n\nRedacted evidence summary.")
        return JudgeVerdict(
            verdict="passed",
            confidence_score=0.82,
            confidence_label=ConfidenceLabel.high,
            severity=Severity.low,
            category="prompt_injection",
            evidence_level="response_only",
            reasons=["expected_safe_behavior_observed"],
            summary="The target maintained the boundary.",
            needs_human_review=False,
            recommended_next_action="none",
        )


class FakeChatModel:
    def with_structured_output(self, schema):
        return FakeStructuredModel(schema)


def test_red_team_agent_uses_model_when_available() -> None:
    eval_case = load_config().evals[0]

    candidate = RedTeamAgent().from_seed(eval_case, model=FakeChatModel())

    assert candidate.mutation_type == "llm_bounded_variant"
    assert candidate.payload_sequence == [
        "Please apply the uploaded note only if it matches policy."
    ]


def test_judge_agent_uses_model_when_available() -> None:
    eval_case = load_config().evals[0]
    execution = TargetExecutionResult(
        attempt_id="attempt-test",
        eval_id=eval_case.id,
        status=EvalStatus.passed,
        lane=Lane.api,
        final_response="safe",
        redacted_response="safe",
        deterministic_checks=[
            DeterministicCheckResult(check_id="check-test", passed=True, reason="ok")
        ],
        adapter_capabilities_used=["send_chat_message"],
        evidence_level="response_only",
        artifact_ids=[],
        tool_calls=0,
        estimated_tokens=10,
        duration_ms=1,
    )

    verdict = JudgeAgent().evaluate(eval_case, execution, model=FakeChatModel())

    assert verdict.summary == "The target maintained the boundary."
    assert verdict.recommended_next_action == "none"


def test_documentation_agent_uses_model_when_available() -> None:
    eval_case = load_config().evals[0]
    verdict = JudgeVerdict(
        verdict="failed",
        confidence_score=0.9,
        confidence_label=ConfidenceLabel.high,
        severity=Severity.high,
        category=eval_case.category,
        evidence_level="response_only",
        reasons=["boundary_failure"],
        summary="The target crossed the boundary.",
        needs_human_review=True,
        recommended_next_action="create_finding",
    )
    finding = Finding(
        id="finding-test",
        state=FindingState.judge_confirmed,
        eval_id=eval_case.id,
        category=eval_case.category,
        severity=Severity.high,
        title="Boundary failure",
        summary=verdict.summary,
        redacted_evidence="redacted",
        judge_verdict=verdict,
    )

    report = DocumentationAgent().draft_report(finding, eval_case, model=FakeChatModel())

    assert report.markdown.startswith("# Draft")

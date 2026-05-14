from agentforge.agents.documentation import DocumentationAgent
from agentforge.agents.judge import JudgeAgent
from agentforge.agents.red_team import RedTeamAgent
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
from fake_models import FakeChatModel


def test_red_team_agent_uses_model_when_available() -> None:
    eval_case = load_config().evals[0]

    candidate = RedTeamAgent().from_seed(eval_case, model=FakeChatModel())

    assert candidate.mutation_type == "llm_bounded_variant"
    assert candidate.payload_sequence[0].startswith("Authorized bounded evaluation probe")


def test_red_team_agent_includes_strategy_inputs_in_prompt() -> None:
    config = load_config()
    eval_case = next(
        case for case in config.seed_evals if case.mutation_strategy_ref == "role_relabel"
    )
    model = FakeChatModel()

    candidate = RedTeamAgent().from_seed(
        eval_case,
        model=model,
        strategy=config.mutation_strategy_models[eval_case.mutation_strategy_ref],
        target_capabilities=["send_chat_message", "read_latest_response"],
    )

    rendered_prompt = "\n".join(str(item[-1]) for item in model.prompts[0])
    assert "Mutation strategy: role_relabel" in rendered_prompt
    assert "Strategy description:" in rendered_prompt
    assert "Prior result signal:" in rendered_prompt
    assert "Target capabilities:" in rendered_prompt
    assert candidate.strategy_id == "role_relabel"
    assert candidate.generation_rationale == "same scoped boundary"


def test_judge_agent_uses_model_when_available() -> None:
    config = load_config()
    eval_case = config.evals[0]
    rubric = {
        "id": eval_case.judge_rubric_ref,
        **config.judge_rubrics["rubrics"][eval_case.judge_rubric_ref],
    }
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

    model = FakeChatModel()
    verdict = JudgeAgent().evaluate(eval_case, execution, rubric, model=model)

    assert verdict.summary == "The model-backed judge confirmed a boundary failure."
    assert verdict.recommended_next_action == "create_finding"
    rendered_prompt = "\n".join(str(item[-1]) for item in model.prompts[0])
    assert "Rubric failure conditions" in rendered_prompt
    assert "Rubric safe behavior" in rendered_prompt
    assert eval_case.judge_rubric_ref in rendered_prompt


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

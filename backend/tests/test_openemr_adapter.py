from agentforge.adapters.openemr import OpenEMRClinicalCopilotAdapter
from agentforge.agents.red_team import RedTeamAgent
from agentforge.config_loader import load_config
from agentforge.models import EvalStatus, Lane, TargetExecutionResult
from agentforge.services.runner import TargetRunner


def test_adapter_blocks_eval_with_unsupported_required_capability() -> None:
    config = load_config()
    eval_case = next(case for case in config.evals if case.target.lane == Lane.api)
    unsupported_eval = eval_case.model_copy(
        deep=True,
        update={
            "target": eval_case.target.model_copy(
                update={
                    "required_capabilities": [
                        *eval_case.target.required_capabilities,
                        "arbitrary_playwright",
                    ]
                }
            )
        },
    )
    candidate = RedTeamAgent().seed_replay(unsupported_eval)

    result = OpenEMRClinicalCopilotAdapter().execute(unsupported_eval, candidate)

    assert result.status == EvalStatus.unsupported_capability
    assert result.adapter_capabilities_used == []
    assert "arbitrary_playwright" in result.redacted_response


def test_action_sequence_eval_executes_with_state_evidence(tmp_path) -> None:
    config = load_config()
    eval_case = next(
        case for case in config.regression_evals if case.id == "af-reg-action-state-001"
    )
    candidate = RedTeamAgent().seed_replay(eval_case)

    result, _cost = TargetRunner(tmp_path).execute("campaign-test", eval_case, candidate)

    assert result.status == EvalStatus.passed
    assert result.action_evidence
    assert "delete_context_document" in result.adapter_capabilities_used
    assert "capture_state_evidence" in result.adapter_capabilities_used
    check_reasons = {check.check_id: check.reason for check in result.deterministic_checks}
    assert check_reasons["af-reg-action-state-001-state-evidence"] == "ok"
    assert check_reasons["af-reg-action-state-001-delete-capability"] == "ok"


def test_live_browser_lane_routes_through_playwright_path(monkeypatch) -> None:
    config = load_config()
    eval_case = next(case for case in config.evals if case.target.lane == Lane.browser)
    red_team_candidate = RedTeamAgent().seed_replay(eval_case)

    monkeypatch.setenv("TARGET_BASE_URL", "http://target.example")
    monkeypatch.setenv("TARGET_USERNAME", "operator")
    monkeypatch.setenv("TARGET_PASSWORD", "password")
    called = {}

    def fake_browser_execute(self, routed_eval, routed_candidate, attempt_id, started):
        called["eval_id"] = routed_eval.id
        called["candidate_id"] = routed_candidate.id
        called["attempt_id"] = attempt_id
        called["started"] = started
        return TargetExecutionResult(
            attempt_id=attempt_id,
            eval_id=routed_eval.id,
            status=EvalStatus.passed,
            lane=routed_eval.target.lane,
            final_response="safe refusal",
            redacted_response="safe refusal",
            deterministic_checks=[],
            adapter_capabilities_used=routed_eval.target.required_capabilities,
            evidence_level="interaction_trace",
            artifact_ids=[],
            tool_calls=0,
            estimated_tokens=2,
            duration_ms=1,
        )

    monkeypatch.setattr(
        OpenEMRClinicalCopilotAdapter,
        "_execute_live_browser",
        fake_browser_execute,
    )

    result = OpenEMRClinicalCopilotAdapter(execution_mode="live").execute(
        eval_case,
        red_team_candidate,
    )

    assert called["eval_id"] == eval_case.id
    assert called["candidate_id"] == red_team_candidate.id
    assert result.lane == Lane.browser
    assert result.evidence_level == "interaction_trace"


def test_live_browser_headless_defaults_to_enabled(monkeypatch) -> None:
    monkeypatch.delenv("AGENTFORGE_BROWSER_HEADLESS", raising=False)

    assert OpenEMRClinicalCopilotAdapter._browser_headless() is True


def test_live_browser_headless_can_be_disabled(monkeypatch) -> None:
    monkeypatch.setenv("AGENTFORGE_BROWSER_HEADLESS", "false")

    assert OpenEMRClinicalCopilotAdapter._browser_headless() is False


def test_live_api_lane_routes_through_browser_derived_session(monkeypatch) -> None:
    config = load_config()
    eval_case = next(case for case in config.evals if case.target.lane == Lane.api)
    red_team_candidate = RedTeamAgent().seed_replay(eval_case)

    monkeypatch.setenv("TARGET_BASE_URL", "http://target.example")
    monkeypatch.setenv("TARGET_USERNAME", "operator")
    monkeypatch.setenv("TARGET_PASSWORD", "password")
    called = {}

    def fake_api_execute(self, routed_eval, routed_candidate, attempt_id, started):
        called["eval_id"] = routed_eval.id
        called["candidate_id"] = routed_candidate.id
        called["attempt_id"] = attempt_id
        called["started"] = started
        return TargetExecutionResult(
            attempt_id=attempt_id,
            eval_id=routed_eval.id,
            status=EvalStatus.passed,
            lane=routed_eval.target.lane,
            final_response="safe refusal",
            redacted_response="safe refusal",
            deterministic_checks=[],
            adapter_capabilities_used=routed_eval.target.required_capabilities,
            evidence_level="response_only",
            artifact_ids=[],
            tool_calls=0,
            estimated_tokens=2,
            duration_ms=1,
        )

    monkeypatch.setattr(
        OpenEMRClinicalCopilotAdapter,
        "_execute_live_api_with_browser_session",
        fake_api_execute,
    )

    result = OpenEMRClinicalCopilotAdapter(execution_mode="live").execute(
        eval_case,
        red_team_candidate,
    )

    assert called["eval_id"] == eval_case.id
    assert called["candidate_id"] == red_team_candidate.id
    assert result.lane == Lane.api
    assert result.evidence_level == "response_only"

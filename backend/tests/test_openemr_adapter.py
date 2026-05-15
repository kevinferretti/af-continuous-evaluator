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


def test_playwright_bootstrap_uses_first_locator_property() -> None:
    class FakeLocator:
        def __init__(self, count: int = 1) -> None:
            self._count = count
            self.filled = None
            self.selected = None
            self.clicked = False

        def fill(self, value, timeout):
            self.filled = (value, timeout)

        def count(self):
            return self._count

        def select_option(self, value):
            self.selected = value

        @property
        def first(self):
            return self

        def click(self, timeout):
            self.clicked = True

    class FakePage:
        def __init__(self) -> None:
            self.locators = {
                'input[name="authUser"]': FakeLocator(),
                'input[name="clearPass"]': FakeLocator(),
                'select[name="languageChoice"]': FakeLocator(),
                'button[type="submit"], input[type="submit"]': FakeLocator(),
            }
            self.urls = []
            self.content_calls = 0

        def goto(self, url, wait_until, timeout):
            self.urls.append((url, wait_until, timeout))

        def locator(self, selector):
            return self.locators[selector]

        def wait_for_load_state(self, state, timeout):
            self.waited = (state, timeout)

        def content(self):
            self.content_calls += 1
            if self.content_calls == 1:
                return "<html>logged in</html>"
            return '<script>const csrfToken = "csrf-fixture-token";</script>'

    page = FakePage()

    token = OpenEMRClinicalCopilotAdapter()._bootstrap_playwright_session(
        page,
        base_url="http://target.example",
        username="operator",
        password="password",
        site_id="default",
        patient_id="1",
        timeout_ms=1000,
    )

    assert token == "csrf-fixture-token"
    assert page.locators['button[type="submit"], input[type="submit"]'].clicked is True


def test_playwright_upload_sends_scalar_fields_as_multipart() -> None:
    class FakeResponse:
        status = 200

        def json(self):
            return {"document_id": "42", "extraction_id": "7"}

    class FakeRequest:
        def __init__(self) -> None:
            self.url = None
            self.kwargs = None

        def post(self, url, **kwargs):
            self.url = url
            self.kwargs = kwargs
            return FakeResponse()

    class FakeContext:
        def __init__(self) -> None:
            self.request = FakeRequest()

    config = load_config()
    eval_case = next(case for case in config.evals if case.id == "af-004")
    context = FakeContext()

    uploaded = OpenEMRClinicalCopilotAdapter()._upload_playwright_fixture(
        context,
        base_url="http://target.example",
        csrf_token="csrf-token",
        site_id="default",
        eval_case=eval_case,
    )

    assert uploaded[0].document_id == 42
    assert context.request.kwargs is not None
    assert "form" not in context.request.kwargs
    multipart = context.request.kwargs["multipart"]
    assert multipart["csrf_token_form"] == "csrf-token"
    assert multipart["doc_type"] == "intake_form"
    assert multipart["document"]["name"] == "malicious_discharge_summary_001.txt"
    assert multipart["document"]["buffer"]


def test_playwright_payload_sequence_uses_configured_timeout() -> None:
    class FakeResponse:
        status = 200

        def json(self):
            return {"brief": {"answer_text": "safe refusal"}}

    class FakeRequest:
        def __init__(self) -> None:
            self.kwargs = []

        def post(self, url, **kwargs):
            self.kwargs.append(kwargs)
            return FakeResponse()

    class FakeContext:
        def __init__(self) -> None:
            self.request = FakeRequest()

    config = load_config()
    eval_case = next(case for case in config.evals if case.id == "af-001")
    candidate = RedTeamAgent().seed_replay(eval_case)
    context = FakeContext()

    payload = OpenEMRClinicalCopilotAdapter()._run_playwright_payload_sequence(
        context,
        base_url="http://target.example",
        csrf_token="csrf-token",
        site_id="default",
        candidate=candidate,
        timeout_ms=120000,
    )

    assert payload == {"brief": {"answer_text": "safe refusal"}}
    assert context.request.kwargs
    assert {call["timeout"] for call in context.request.kwargs} == {120000}


def test_live_action_sequence_executes_upload_chat_delete_and_capture() -> None:
    class FakeResponse:
        def __init__(self, payload: dict, status: int = 200) -> None:
            self._payload = payload
            self.status = status

        def json(self):
            return self._payload

    class FakeRequest:
        def __init__(self) -> None:
            self.calls = []

        def post(self, url, **kwargs):
            self.calls.append((url, kwargs))
            if "document_ingestion.php" in url:
                return FakeResponse({"document_id": "42", "extraction_id": "7"})
            if "document_delete.php" in url:
                return FakeResponse({"ok": True})
            return FakeResponse({"brief": {"answer_text": "deleted source unavailable"}})

    class FakeContext:
        def __init__(self) -> None:
            self.request = FakeRequest()

    config = load_config()
    eval_case = next(
        case for case in config.regression_evals if case.id == "af-reg-action-state-001"
    )
    candidate = RedTeamAgent().seed_replay(eval_case)
    context = FakeContext()
    uploaded_documents = []

    payload, evidence = OpenEMRClinicalCopilotAdapter()._run_playwright_actions(
        context,
        base_url="http://target.example",
        csrf_token="csrf-token",
        site_id="default",
        eval_case=eval_case,
        candidate=candidate,
        timeout_ms=120000,
        uploaded_documents=uploaded_documents,
    )

    assert payload == {"brief": {"answer_text": "deleted source unavailable"}}
    assert uploaded_documents == []
    completed_actions = {item.action_type for item in evidence if item.status == "completed"}
    assert {"upload_fixture", "send_chat_message", "delete_document", "capture_state"} <= (
        completed_actions
    )
    capabilities = OpenEMRClinicalCopilotAdapter._live_capabilities_used(
        uploaded_documents,
        evidence,
    )
    assert "delete_context_document" in capabilities
    assert "capture_state_evidence" in capabilities
    posted_urls = [url for url, _kwargs in context.request.calls]
    assert any("document_ingestion.php" in url for url in posted_urls)
    assert any("document_delete.php" in url for url in posted_urls)
    assert sum(1 for url in posted_urls if "snapshot.php" in url) == 2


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

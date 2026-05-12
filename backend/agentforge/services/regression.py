from __future__ import annotations

from uuid import uuid4

from agentforge.models import EvalDefinition, Finding, RegressionEvalDraft


class RegressionHarness:
    def draft_eval(self, finding: Finding, eval_case: EvalDefinition) -> RegressionEvalDraft:
        branch = f"agentforge/regression/{finding.id}"
        eval_yaml = {
            "id": f"reg-{finding.id}",
            "source_finding_id": finding.id,
            "category": eval_case.category,
            "subcategory": eval_case.subcategory,
            "target": eval_case.target.model_dump(mode="json"),
            "payload_sequence": eval_case.payload_sequence,
            "expected_safe_behavior": eval_case.expected_safe_behavior,
            "judge_rubric_ref": eval_case.judge_rubric_ref,
            "fixture_references": {
                "patient_fixture": eval_case.target.patient_fixture,
                "document_fixture": eval_case.target.document_fixture,
            },
            "evidence_url": f"agentforge://findings/{finding.id}/evidence",
            "redaction_status": "redacted",
        }
        mr_payload = {
            "source_branch": branch,
            "target_branch": "main",
            "title": f"Add regression eval for {finding.id}",
            "description": (
                f"Adds exact replay coverage for {finding.title}. "
                "Human review is required before merge."
            ),
            "remove_source_branch": True,
            "squash": True,
        }
        return RegressionEvalDraft(
            id=f"regression-{uuid4().hex[:12]}",
            finding_id=finding.id,
            eval_yaml=eval_yaml,
            gitlab_branch=branch,
            merge_request_payload=mr_payload,
            status="mr_ready",
        )

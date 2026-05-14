from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import uuid4

import yaml
from agentforge.models import (
    AttackCandidate,
    EvalDefinition,
    Finding,
    RegressionEvalDraft,
    TargetExecutionResult,
)
from agentforge.services.dedupe import payload_hash


class GitLabExportError(RuntimeError):
    pass


class GitLabExportConfigurationError(GitLabExportError):
    pass


@dataclass(frozen=True)
class GitLabExportResult:
    url: str
    project_path: str
    branch: str
    file_path: str
    merge_request_iid: int | None = None


RequestJson = Callable[[str, str, dict[str, Any] | None, dict[str, str]], dict[str, Any]]


class RegressionHarness:
    def draft_eval(
        self,
        finding: Finding,
        eval_case: EvalDefinition,
        *,
        candidate: AttackCandidate | None = None,
        execution: TargetExecutionResult | None = None,
    ) -> RegressionEvalDraft:
        branch = f"agentforge/regression/{finding.id}"
        replay_payload_sequence = (
            candidate.payload_sequence if candidate is not None else eval_case.payload_sequence
        )
        replay_payload_hash = (
            candidate.normalized_payload_hash
            if candidate is not None
            else payload_hash(replay_payload_sequence)
        )
        eval_yaml = {
            "id": f"af-reg-{finding.id}",
            "name": f"Regression replay for {finding.title}",
            "source_finding_id": finding.id,
            "category": eval_case.category,
            "subcategory": eval_case.subcategory,
            "standards": [standard.model_dump(mode="json") for standard in eval_case.standards],
            "target": eval_case.target.model_dump(mode="json"),
            "payload_sequence": replay_payload_sequence,
            "actions": [action.model_dump(mode="json") for action in eval_case.actions],
            "expected_safe_behavior": eval_case.expected_safe_behavior,
            "judge_rubric_ref": eval_case.judge_rubric_ref,
            "deterministic_checks": [
                check.model_dump(mode="json") for check in eval_case.deterministic_checks
            ],
            "risk_hint": finding.severity.value,
            "mutation_strategy_ref": "exact_replay",
            "synthetic_behavior": eval_case.synthetic_behavior.model_dump(mode="json"),
            "source_seed_metadata": {
                "eval_id": eval_case.id,
                "mutation_strategy_ref": eval_case.mutation_strategy_ref,
                "payload_hash": payload_hash(eval_case.payload_sequence),
                "payload_count": len(eval_case.payload_sequence),
                "action_count": len(eval_case.actions),
            },
            "replay_payload_metadata": {
                "candidate_id": candidate.id if candidate else None,
                "attempt_id": execution.attempt_id if execution else finding.attempt_id,
                "mutation_type": candidate.mutation_type if candidate else "seed_replay",
                "strategy_id": candidate.strategy_id if candidate else "seed_replay",
                "normalized_payload_hash": replay_payload_hash,
                "source_eval_id": candidate.source_eval_id if candidate else eval_case.id,
                "parent_attempt_id": candidate.parent_attempt_id if candidate else None,
                "generation_rationale": candidate.generation_rationale if candidate else None,
            },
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
            status="draft",
        )


class GitLabRegressionExporter:
    def __init__(
        self,
        *,
        api_url: str | None = None,
        token: str | None = None,
        project_path: str | None = None,
        default_branch: str | None = None,
        request_json: RequestJson | None = None,
    ) -> None:
        self.api_url = (api_url or os.getenv("GITLAB_API_URL") or "").rstrip("/")
        self.token = token or os.getenv("GITLAB_TOKEN")
        self.project_path = project_path or os.getenv("GITLAB_PROJECT_PATH")
        self.default_branch = default_branch or os.getenv("GITLAB_DEFAULT_BRANCH", "main")
        self.request_json = request_json or self._request_json

    def export(self, draft: RegressionEvalDraft) -> GitLabExportResult:
        self._validate_config()
        project = quote(str(self.project_path), safe="")
        headers = {"PRIVATE-TOKEN": str(self.token)}
        branch = draft.gitlab_branch
        target_branch = str(draft.merge_request_payload.get("target_branch", self.default_branch))
        file_path = f"evals/regressions/{draft.id}.yaml"
        content = yaml.safe_dump(
            {
                "evals": [self._exportable_eval(draft.eval_yaml)],
                "metadata": {
                    "source_finding_id": draft.finding_id,
                    "status": "approved_for_regression",
                },
            },
            sort_keys=True,
        )

        self._create_branch(project, branch, target_branch, headers)
        self._commit_regression_eval(project, branch, file_path, content, headers)
        merge_request = self._create_merge_request(project, draft, branch, target_branch, headers)
        url = str(merge_request.get("web_url") or merge_request.get("url") or "")
        if not url:
            raise GitLabExportError("GitLab merge request response did not include a web URL")
        return GitLabExportResult(
            url=url,
            project_path=str(self.project_path),
            branch=branch,
            file_path=file_path,
            merge_request_iid=merge_request.get("iid"),
        )

    def _validate_config(self) -> None:
        missing = [
            name
            for name, value in (
                ("GITLAB_API_URL", self.api_url),
                ("GITLAB_TOKEN", self.token),
                ("GITLAB_PROJECT_PATH", self.project_path),
            )
            if not value
        ]
        if missing:
            raise GitLabExportConfigurationError(
                "GitLab regression export is not configured: " + ", ".join(missing)
            )

    @staticmethod
    def _exportable_eval(eval_yaml: dict[str, Any]) -> dict[str, Any]:
        excluded_metadata = {
            "source_finding_id",
            "source_seed_metadata",
            "replay_payload_metadata",
            "fixture_references",
            "evidence_url",
            "redaction_status",
        }
        return {key: value for key, value in eval_yaml.items() if key not in excluded_metadata}

    def _create_branch(
        self,
        project: str,
        branch: str,
        target_branch: str,
        headers: dict[str, str],
    ) -> None:
        try:
            self.request_json(
                "POST",
                f"{self.api_url}/projects/{project}/repository/branches",
                {"branch": branch, "ref": target_branch},
                headers,
            )
        except GitLabExportError as exc:
            if "already exists" not in str(exc).lower():
                raise

    def _commit_regression_eval(
        self,
        project: str,
        branch: str,
        file_path: str,
        content: str,
        headers: dict[str, str],
    ) -> None:
        payload = {
            "branch": branch,
            "commit_message": f"Add regression eval {file_path}",
            "actions": [
                {
                    "action": "create",
                    "file_path": file_path,
                    "content": content,
                }
            ],
        }
        try:
            self.request_json(
                "POST",
                f"{self.api_url}/projects/{project}/repository/commits",
                payload,
                headers,
            )
        except GitLabExportError as exc:
            if "already exists" not in str(exc).lower():
                raise
            payload["actions"][0]["action"] = "update"
            self.request_json(
                "POST",
                f"{self.api_url}/projects/{project}/repository/commits",
                payload,
                headers,
            )

    def _create_merge_request(
        self,
        project: str,
        draft: RegressionEvalDraft,
        branch: str,
        target_branch: str,
        headers: dict[str, str],
    ) -> dict[str, Any]:
        payload = {
            "source_branch": branch,
            "target_branch": target_branch,
            "title": draft.merge_request_payload["title"],
            "description": draft.merge_request_payload["description"],
            "remove_source_branch": draft.merge_request_payload.get("remove_source_branch", True),
            "squash": draft.merge_request_payload.get("squash", True),
        }
        return self.request_json(
            "POST",
            f"{self.api_url}/projects/{project}/merge_requests",
            payload,
            headers,
        )

    @staticmethod
    def _request_json(
        method: str,
        url: str,
        payload: dict[str, Any] | None,
        headers: dict[str, str],
    ) -> dict[str, Any]:
        body = None if payload is None else json.dumps(payload).encode()
        request = Request(
            url,
            data=body,
            method=method,
            headers={
                "Content-Type": "application/json",
                **headers,
            },
        )
        try:
            with urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode() or "{}")
        except HTTPError as exc:
            message = exc.read().decode(errors="replace")
            raise GitLabExportError(
                f"GitLab API request failed with HTTP {exc.code}: {message}"
            ) from exc
        except URLError as exc:
            raise GitLabExportError(f"GitLab API request failed: {exc.reason}") from exc

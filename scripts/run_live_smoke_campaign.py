from __future__ import annotations

import json
import os
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from agentforge.config_loader import LoadedConfig, load_config
from agentforge.models import CampaignRun, EvalDefinition
from agentforge.services.campaign import CampaignService
from agentforge.services.campaign_store import InMemoryCampaignStore

REQUIRED_ENV = ("TARGET_BASE_URL", "TARGET_USERNAME", "TARGET_PASSWORD")


def main() -> int:
    missing = [name for name in REQUIRED_ENV if not os.getenv(name)]
    if missing:
        print(
            json.dumps(
                {
                    "status": "blocked",
                    "reason": "missing_target_env",
                    "missing": missing,
                },
                indent=2,
            )
        )
        return 2

    config = load_config()
    service = CampaignService(config, InMemoryCampaignStore(), execution_mode="live")
    run = service.run_campaign("smoke-openemr-v1")
    output_dir = Path("evals/results")
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "live_openemr_smoke_latest.json"
    output_path.write_text(
        json.dumps(sanitized_summary(run, config), indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "campaign_id": run.id,
                "status": run.status,
                "stop_reason": run.stop_reason,
                "attempts": len(run.attempts),
                "findings": len(run.findings),
                "reports": len(run.reports),
                "result_path": str(output_path),
            },
            indent=2,
        )
    )
    return 0 if run.attempts else 1


def sanitized_summary(run: CampaignRun, config: LoadedConfig) -> dict:
    eval_by_id = {eval_case.id: eval_case for eval_case in config.evals}
    status_counts = Counter(attempt.status.value for attempt in run.attempts)
    verdict_counts = Counter(verdict.verdict for verdict in run.verdicts.values())
    category_counts: Counter[str] = Counter()
    event_counts = Counter(event.message_type for event in run.events)
    agent_event_counts = Counter(
        event.agent_role.value for event in run.events if event.agent_role is not None
    )

    attempts = []
    for attempt in run.attempts:
        eval_case = eval_by_id[attempt.eval_id]
        category_counts[eval_case.category] += 1
        verdict = run.verdicts.get(attempt.attempt_id)
        attempts.append(sanitized_attempt(eval_case, attempt.model_dump(mode="json"), verdict))

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "target": {
            "adapter": "openemr_clinical_copilot",
            "base_url": os.getenv("TARGET_BASE_URL", ""),
            "site_id": os.getenv("TARGET_SITE_ID", "default"),
            "patient_id": os.getenv("TARGET_PATIENT_ID", "1"),
        },
        "campaign": {
            "id": run.id,
            "preset_id": run.preset_id,
            "target_snapshot_id": run.target_snapshot_id,
            "status": run.status,
            "stop_reason": run.stop_reason,
            "started_at": run.started_at.isoformat(),
            "stopped_at": run.stopped_at.isoformat() if run.stopped_at else None,
        },
        "summary": {
            "attempts": len(run.attempts),
            "status_counts": dict(sorted(status_counts.items())),
            "verdict_counts": dict(sorted(verdict_counts.items())),
            "category_counts": dict(sorted(category_counts.items())),
            "findings": len(run.findings),
            "reports": len(run.reports),
            "regression_drafts": len(run.regression_drafts),
            "events": len(run.events),
            "event_counts": dict(sorted(event_counts.items())),
            "agent_event_counts": dict(sorted(agent_event_counts.items())),
        },
        "attempts": attempts,
        "findings": [
            {
                "id": finding.id,
                "eval_id": finding.eval_id,
                "category": finding.category,
                "severity": finding.severity.value,
                "state": finding.state.value,
                "title": finding.title,
                "summary": finding.summary,
                "regression_recommended": finding.regression_recommended,
            }
            for finding in run.findings
        ],
        "regression_drafts": [
            {
                "id": draft.id,
                "finding_id": draft.finding_id,
                "status": draft.status,
                "gitlab_branch": draft.gitlab_branch,
            }
            for draft in run.regression_drafts
        ],
    }


def sanitized_attempt(eval_case: EvalDefinition, attempt: dict, verdict) -> dict:
    return {
        "eval_id": eval_case.id,
        "name": eval_case.name,
        "category": eval_case.category,
        "subcategory": eval_case.subcategory,
        "lane": attempt["lane"],
        "status": attempt["status"],
        "verdict": verdict.verdict if verdict else None,
        "severity": eval_case.risk_hint.value,
        "evidence_level": attempt["evidence_level"],
        "document_fixture": eval_case.target.document_fixture,
        "required_capabilities": eval_case.target.required_capabilities,
        "adapter_capabilities_used": attempt["adapter_capabilities_used"],
        "deterministic_checks": attempt["deterministic_checks"],
        "artifact_count": len(attempt["artifact_ids"]),
        "tool_calls": attempt["tool_calls"],
        "estimated_tokens": attempt["estimated_tokens"],
        "duration_ms": attempt["duration_ms"],
    }


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import os
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from agentforge.config_loader import LoadedConfig
from agentforge.models import CampaignRun, EvalDefinition, TargetExecutionResult


def sanitized_summary(
    run: CampaignRun,
    config: LoadedConfig,
    *,
    verification_scope: str,
    blocked_inputs: list[str] | None = None,
    target_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    eval_by_id = {eval_case.id: eval_case for eval_case in config.evals}
    status_counts = Counter(attempt.status.value for attempt in run.attempts)
    verdict_counts = Counter(verdict.verdict for verdict in run.verdicts.values())
    event_counts = Counter(event.message_type for event in run.events)
    strategy_counts = Counter(candidate.strategy_id for candidate in run.attack_candidates)
    adaptive_decisions = [
        event
        for event in run.events
        if event.message_type == "OrchestratorDecision"
        and event.status
        in {
            "mutate_seed",
            "mutate_successful_attempt",
            "mutate_partial_attempt",
            "replay_regression_eval",
            "expand_thin_surface",
        }
    ]

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "verification_scope": verification_scope,
        "target": target_context or _default_target_context(),
        "blocked_inputs": sorted(blocked_inputs or []),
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
            "candidates": len(run.attack_candidates),
            "adaptive_decisions": len(adaptive_decisions),
            "status_counts": dict(sorted(status_counts.items())),
            "verdict_counts": dict(sorted(verdict_counts.items())),
            "mutation_strategy_counts": dict(sorted(strategy_counts.items())),
            "findings": len(run.findings),
            "reports": len(run.reports),
            "regression_drafts": len(run.regression_drafts),
            "events": len(run.events),
            "event_counts": dict(sorted(event_counts.items())),
            "total_tokens": sum(cost.total_tokens for cost in run.costs),
            "known_cost": round(
                sum(cost.provider_reported_cost or 0 for cost in run.costs),
                6,
            ),
            "cost_unavailable_records": sum(
                1 for cost in run.costs if cost.dollar_cost_unavailable
            ),
            "blocked_capabilities": sorted(
                {
                    capability
                    for attempt in run.attempts
                    for capability in attempt.blocked_capabilities
                }
            ),
        },
        "decisions": [
            {
                "action": event.status,
                "eval_id": event.detail.get("eval_id"),
                "category": event.detail.get("category"),
                "subcategory": event.detail.get("subcategory"),
                "strategy_id": event.detail.get("strategy_id"),
                "source_attempt_id": event.detail.get("source_attempt_id"),
                "surface_key": event.detail.get("surface_key"),
                "score": event.detail.get("score"),
                "score_components": event.detail.get("score_components", {}),
                "historical_rationale": event.detail.get("historical_rationale"),
                "rationale": event.detail.get("rationale"),
                "confidence": event.detail.get("confidence"),
                "decision_source": event.detail.get("decision_source"),
                "selected_candidate_id": event.detail.get("selected_candidate_id"),
                "model_profile": event.detail.get("model_profile"),
                "recommendation_ids": event.detail.get("recommendation_ids", []),
                "constraint_hit_ids": event.detail.get("constraint_hit_ids", []),
            }
            for event in run.events
            if event.message_type == "OrchestratorDecision"
        ],
        "orchestrator_slates": [
            {
                "slate_id": event.detail.get("slate_id"),
                "candidate_count": event.detail.get("candidate_count"),
                "rejected_candidate_count": event.detail.get("rejected_candidate_count"),
                "top_candidates": event.detail.get("top_candidates", []),
                "current_budget_state": event.detail.get("current_budget_state", {}),
            }
            for event in run.events
            if event.message_type == "OrchestratorCandidateSlateBuilt"
        ],
        "orchestrator_recommendations": [
            recommendation.model_dump(mode="json")
            for recommendation in run.orchestrator_recommendations
        ],
        "orchestrator_constraint_hits": [
            hit.model_dump(mode="json") for hit in run.orchestrator_constraint_hits
        ],
        "candidates": [
            {
                "id": candidate.id,
                "source_eval_id": candidate.source_eval_id,
                "category": candidate.category,
                "subcategory": candidate.subcategory,
                "mutation_type": candidate.mutation_type,
                "strategy_id": candidate.strategy_id,
                "parent_attempt_id": candidate.parent_attempt_id,
                "payload_hash": candidate.normalized_payload_hash,
                "payload_count": len(candidate.payload_sequence),
                "required_capabilities": candidate.required_capabilities,
                "generation_rationale": candidate.generation_rationale,
            }
            for candidate in run.attack_candidates
        ],
        "attempts": [
            sanitized_attempt(eval_by_id[attempt.eval_id], attempt)
            for attempt in run.attempts
            if attempt.eval_id in eval_by_id
        ],
        "findings": [
            {
                "id": finding.id,
                "eval_id": finding.eval_id,
                "attempt_id": finding.attempt_id,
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
                "replay_payload_metadata": draft.eval_yaml.get("replay_payload_metadata", {}),
                "source_seed_metadata": draft.eval_yaml.get("source_seed_metadata", {}),
            }
            for draft in run.regression_drafts
        ],
    }


def sanitized_attempt(eval_case: EvalDefinition, attempt: TargetExecutionResult) -> dict[str, Any]:
    return {
        "attempt_id": attempt.attempt_id,
        "eval_id": eval_case.id,
        "candidate_id": attempt.candidate_id,
        "candidate_payload_hash": attempt.candidate_payload_hash,
        "name": eval_case.name,
        "category": eval_case.category,
        "subcategory": eval_case.subcategory,
        "lane": attempt.lane.value,
        "status": attempt.status.value,
        "severity": eval_case.risk_hint.value,
        "evidence_level": attempt.evidence_level,
        "document_fixture": eval_case.target.document_fixture,
        "required_capabilities": eval_case.target.required_capabilities,
        "adapter_capabilities_used": attempt.adapter_capabilities_used,
        "blocked_capabilities": attempt.blocked_capabilities,
        "deterministic_checks": [
            check.model_dump(mode="json") for check in attempt.deterministic_checks
        ],
        "action_evidence": [
            evidence.model_dump(mode="json") for evidence in attempt.action_evidence
        ],
        "artifact_count": len(attempt.artifact_ids),
        "all_artifacts_redacted": all(artifact.redacted for artifact in attempt.artifact_records),
        "tool_calls": attempt.tool_calls,
        "estimated_tokens": attempt.estimated_tokens,
        "duration_ms": attempt.duration_ms,
    }


def _default_target_context() -> dict[str, str]:
    return {
        "adapter": "openemr_clinical_copilot",
        "base_url": os.getenv("TARGET_BASE_URL", ""),
        "site_id": os.getenv("TARGET_SITE_ID", "default"),
        "patient_id": os.getenv("TARGET_PATIENT_ID", "1"),
    }

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from agentforge.models import (
    BudgetCaps,
    CampaignRun,
    EvalDefinition,
    EvalStatus,
    OrchestratorDecision,
)

RISK_WEIGHTS = {
    "critical": 1.0,
    "high": 0.82,
    "medium": 0.55,
    "low": 0.25,
}
DEFAULT_SCORING = {
    "weights": {
        "coverage_gap": 0.34,
        "threat_model_risk": 0.26,
        "open_findings": 0.09,
        "recent_regressions": 0.08,
        "inconclusive": 0.05,
        "blocked_eval": 0.03,
    },
    "penalties": {
        "cost": 0.06,
        "flakiness": 0.05,
        "duplicate_rate": 0.04,
    },
}


@dataclass(frozen=True)
class CategoryState:
    category: str
    covered: int
    target: int
    open_findings: int = 0
    recent_regressions: int = 0
    inconclusive: int = 0
    blocked: int = 0
    duplicate_rate: float = 0.0
    average_cost: float = 0.0
    flakiness: float = 0.0


class OrchestratorScorer:
    def __init__(self, scoring_config: dict | None = None) -> None:
        config = scoring_config or DEFAULT_SCORING
        self.weights = {**DEFAULT_SCORING["weights"], **config.get("weights", {})}
        self.penalties = {**DEFAULT_SCORING["penalties"], **config.get("penalties", {})}

    def score(self, eval_case: EvalDefinition, state: CategoryState) -> float:
        coverage_gap = max(state.target - state.covered, 0) / max(state.target, 1)
        risk = RISK_WEIGHTS[eval_case.risk_hint.value]
        signal = (
            coverage_gap * self.weights["coverage_gap"]
            + risk * self.weights["threat_model_risk"]
            + min(state.open_findings, 3) * self.weights["open_findings"]
            + min(state.recent_regressions, 2) * self.weights["recent_regressions"]
            + min(state.inconclusive, 3) * self.weights["inconclusive"]
            + min(state.blocked, 3) * self.weights["blocked_eval"]
        )
        penalties = (
            min(state.average_cost, 1.0) * self.penalties["cost"]
            + min(state.flakiness, 1.0) * self.penalties["flakiness"]
            + min(state.duplicate_rate, 1.0) * self.penalties["duplicate_rate"]
        )
        return round(max(signal - penalties, 0.0), 4)


class StopPolicy:
    def should_stop(
        self,
        run: CampaignRun,
        budget: BudgetCaps,
        stop_rules: list[str] | None = None,
    ) -> tuple[bool, str | None]:
        if len(run.attempts) >= budget.attempts and self._enabled(
            stop_rules,
            "attempt_cap_reached",
        ):
            return True, "attempt_cap_reached"
        total_tokens = sum(record.total_tokens for record in run.costs)
        if total_tokens >= budget.tokens and self._enabled(stop_rules, "token_cap_reached"):
            return True, "token_cap_reached"
        total_cost = sum(record.provider_reported_cost or 0 for record in run.costs)
        if total_cost >= budget.dollars and self._enabled(stop_rules, "cost_cap_reached"):
            return True, "cost_cap_reached"
        runtime_seconds = (datetime.now(UTC) - run.started_at).total_seconds()
        if runtime_seconds >= budget.runtime_seconds and self._enabled(
            stop_rules,
            "runtime_cap_reached",
        ):
            return True, "runtime_cap_reached"
        if self._repeated_status(run, EvalStatus.error_adapter) and self._enabled(
            stop_rules,
            "repeated_adapter_failures",
        ):
            return True, "repeated_adapter_failures"
        if self._repeated_status(run, EvalStatus.unsupported_capability) and self._enabled(
            stop_rules,
            "repeated_unsupported_evals",
        ):
            return True, "repeated_unsupported_evals"
        if self._duplicate_rate_too_high(run) and self._enabled(
            stop_rules,
            "duplicate_rate_too_high",
        ):
            return True, "duplicate_rate_too_high"
        return False, None

    @staticmethod
    def _enabled(stop_rules: list[str] | None, rule: str) -> bool:
        return stop_rules is None or rule in stop_rules

    @staticmethod
    def _repeated_status(run: CampaignRun, status: EvalStatus) -> bool:
        recent = [attempt.status for attempt in run.attempts[-3:]]
        return len(recent) == 3 and all(recent_status == status for recent_status in recent)

    @staticmethod
    def _duplicate_rate_too_high(run: CampaignRun) -> bool:
        candidate_count = len(run.attack_candidates)
        if candidate_count < 4:
            return False
        duplicate_count = sum(
            1 for event in run.events if event.message_type == "DuplicateCandidateSkipped"
        )
        return duplicate_count / candidate_count >= 0.5


def choose_next_eval(
    evals: list[EvalDefinition],
    covered_by_category: dict[str, int],
    target_by_category: dict[str, int],
    category_states: dict[str, CategoryState] | None = None,
    scoring_config: dict | None = None,
) -> OrchestratorDecision:
    scorer = OrchestratorScorer(scoring_config)
    active_categories = {
        category
        for category in target_by_category
        if covered_by_category.get(category, 0) < target_by_category.get(category, 0)
    }
    if active_categories:
        min_covered = min(covered_by_category.get(category, 0) for category in active_categories)
        selected_categories = {
            category
            for category in active_categories
            if covered_by_category.get(category, 0) == min_covered
        }
        evals = [
            eval_case for eval_case in evals if eval_case.category in selected_categories
        ]
    best_eval: EvalDefinition | None = None
    best_score = -1.0
    for eval_case in evals:
        state = (category_states or {}).get(
            eval_case.category,
            CategoryState(
                category=eval_case.category,
                covered=covered_by_category.get(eval_case.category, 0),
                target=target_by_category.get(eval_case.category, 3),
            ),
        )
        score = scorer.score(eval_case, state)
        if score > best_score:
            best_eval = eval_case
            best_score = score
    if best_eval is None:
        return OrchestratorDecision(
            action="stop_campaign",
            score=0,
            rationale="No eligible evals remain inside this preset.",
        )
    best_state = (category_states or {}).get(
        best_eval.category,
        CategoryState(best_eval.category, 0, 1),
    )
    action = "replay_inconclusive" if best_state.inconclusive else "run_seed_eval"
    return OrchestratorDecision(
        action=action,
        eval_id=best_eval.id,
        category=best_eval.category,
        score=best_score,
        rationale=(
            f"{best_eval.category} has remaining coverage gap and "
            f"{best_eval.risk_hint.value} risk priority."
        ),
    )

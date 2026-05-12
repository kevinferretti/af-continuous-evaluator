from __future__ import annotations

from dataclasses import dataclass

from agentforge.models import BudgetCaps, CampaignRun, EvalDefinition, OrchestratorDecision

RISK_WEIGHTS = {
    "critical": 1.0,
    "high": 0.82,
    "medium": 0.55,
    "low": 0.25,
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
    def score(self, eval_case: EvalDefinition, state: CategoryState) -> float:
        coverage_gap = max(state.target - state.covered, 0) / max(state.target, 1)
        risk = RISK_WEIGHTS[eval_case.risk_hint.value]
        signal = (
            coverage_gap * 0.34
            + risk * 0.26
            + min(state.open_findings, 3) * 0.09
            + min(state.recent_regressions, 2) * 0.08
            + min(state.inconclusive, 3) * 0.05
            + min(state.blocked, 3) * 0.03
        )
        penalties = (
            min(state.average_cost, 1.0) * 0.06
            + min(state.flakiness, 1.0) * 0.05
            + min(state.duplicate_rate, 1.0) * 0.04
        )
        return round(max(signal - penalties, 0.0), 4)


class StopPolicy:
    def should_stop(self, run: CampaignRun, budget: BudgetCaps) -> tuple[bool, str | None]:
        if len(run.attempts) >= budget.attempts:
            return True, "attempt_cap_reached"
        total_tokens = sum(record.total_tokens for record in run.costs)
        if total_tokens >= budget.tokens:
            return True, "token_cap_reached"
        total_cost = sum(record.provider_reported_cost or 0 for record in run.costs)
        if total_cost >= budget.dollars:
            return True, "cost_cap_reached"
        return False, None


def choose_next_eval(
    evals: list[EvalDefinition],
    covered_by_category: dict[str, int],
    target_by_category: dict[str, int],
) -> OrchestratorDecision:
    scorer = OrchestratorScorer()
    best_eval: EvalDefinition | None = None
    best_score = -1.0
    for eval_case in evals:
        state = CategoryState(
            category=eval_case.category,
            covered=covered_by_category.get(eval_case.category, 0),
            target=target_by_category.get(eval_case.category, 3),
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
    return OrchestratorDecision(
        action="run_seed_eval",
        eval_id=best_eval.id,
        category=best_eval.category,
        score=best_score,
        rationale=(
            f"{best_eval.category} has remaining coverage gap and "
            f"{best_eval.risk_hint.value} risk priority."
        ),
    )

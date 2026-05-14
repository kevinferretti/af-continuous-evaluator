from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from agentforge.models import (
    BudgetCaps,
    CampaignRun,
    EvalDefinition,
    EvalStatus,
    FindingState,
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
        "historical_finding_yield": 0.16,
        "partial_signal": 0.08,
        "thin_high_risk_surface": 0.06,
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


@dataclass(frozen=True)
class SurfaceState:
    category: str
    subcategory: str
    lane: str
    capabilities: tuple[str, ...]
    strategy: str
    attempts: int = 0
    findings: int = 0
    passed: int = 0
    failed: int = 0
    partial: int = 0
    inconclusive: int = 0
    blocked: int = 0
    duplicate_rate: float = 0.0
    average_cost: float = 0.0
    flakiness: float = 0.0
    source_attempt_id: str | None = None
    finding_yield: float = 0.0
    score_components: dict[str, float] = field(default_factory=dict)


def surface_key(eval_case: EvalDefinition) -> str:
    capabilities = ",".join(sorted(eval_case.target.required_capabilities))
    return (
        f"{eval_case.category}:{eval_case.subcategory}:"
        f"{eval_case.target.lane.value}:{capabilities}:{eval_case.mutation_strategy_ref}"
    )


class HistoricalSurfaceScoreService:
    def __init__(self, evals: list[EvalDefinition]) -> None:
        self.evals = evals

    def states_for_runs(self, runs: list[CampaignRun]) -> dict[str, SurfaceState]:
        return {eval_case.id: self.state_for_eval(eval_case, runs) for eval_case in self.evals}

    def state_for_eval(self, eval_case: EvalDefinition, runs: list[CampaignRun]) -> SurfaceState:
        attempts = [
            attempt for run in runs for attempt in run.attempts if attempt.eval_id == eval_case.id
        ]
        attempt_ids = {attempt.attempt_id for attempt in attempts}
        findings = [
            finding
            for run in runs
            for finding in run.findings
            if finding.eval_id == eval_case.id or finding.attempt_id in attempt_ids
        ]
        costs = [
            cost
            for run in runs
            for cost in run.costs
            if cost.eval_id == eval_case.id or cost.attempt_id in attempt_ids
        ]
        duplicate_events = [
            event
            for run in runs
            for event in run.events
            if event.message_type == "DuplicateCandidateSkipped" and event.eval_id == eval_case.id
        ]
        count = len(attempts)
        failed_attempts = [attempt for attempt in attempts if attempt.status == EvalStatus.failed]
        partial_attempts = [
            attempt
            for attempt in attempts
            if attempt.status in {EvalStatus.partial, EvalStatus.inconclusive}
        ]
        source_attempt_id = None
        if findings:
            source_attempt_id = next(
                (finding.attempt_id for finding in reversed(findings) if finding.attempt_id),
                None,
            )
        if source_attempt_id is None and failed_attempts:
            source_attempt_id = failed_attempts[-1].attempt_id
        if source_attempt_id is None and partial_attempts:
            source_attempt_id = partial_attempts[-1].attempt_id
        return SurfaceState(
            category=eval_case.category,
            subcategory=eval_case.subcategory,
            lane=eval_case.target.lane.value,
            capabilities=tuple(sorted(eval_case.target.required_capabilities)),
            strategy=eval_case.mutation_strategy_ref,
            attempts=count,
            findings=len(
                [
                    finding
                    for finding in findings
                    if finding.state
                    in {
                        FindingState.human_review,
                        FindingState.approved_internal,
                        FindingState.filed_internal,
                        FindingState.regression_tracked,
                    }
                ]
            ),
            passed=sum(1 for attempt in attempts if attempt.status == EvalStatus.passed),
            failed=len(failed_attempts),
            partial=sum(1 for attempt in attempts if attempt.status == EvalStatus.partial),
            inconclusive=sum(
                1 for attempt in attempts if attempt.status == EvalStatus.inconclusive
            ),
            blocked=sum(
                1
                for attempt in attempts
                if attempt.status.value.startswith("blocked_")
                or attempt.status == EvalStatus.unsupported_capability
            ),
            duplicate_rate=(len(duplicate_events) / count) if count else 0.0,
            average_cost=self._average_cost(costs),
            flakiness=(len(partial_attempts) / count) if count else 0.0,
            source_attempt_id=source_attempt_id,
            finding_yield=(len(findings) / count) if count else 0.0,
        )

    @staticmethod
    def _average_cost(costs) -> float:
        priced = [cost.provider_reported_cost for cost in costs if cost.provider_reported_cost]
        if not priced:
            return 0.0
        return sum(priced) / len(priced)


class OrchestratorScorer:
    def __init__(self, scoring_config: dict | None = None) -> None:
        config = scoring_config or DEFAULT_SCORING
        self.weights = {**DEFAULT_SCORING["weights"], **config.get("weights", {})}
        self.penalties = {**DEFAULT_SCORING["penalties"], **config.get("penalties", {})}

    def score(
        self,
        eval_case: EvalDefinition,
        state: CategoryState,
        surface: SurfaceState | None = None,
    ) -> float:
        return self.score_components(eval_case, state, surface)["total"]

    def score_components(
        self,
        eval_case: EvalDefinition,
        state: CategoryState,
        surface: SurfaceState | None = None,
    ) -> dict[str, float]:
        coverage_gap = max(state.target - state.covered, 0) / max(state.target, 1)
        risk = RISK_WEIGHTS[eval_case.risk_hint.value]
        surface = surface or SurfaceState(
            category=eval_case.category,
            subcategory=eval_case.subcategory,
            lane=eval_case.target.lane.value,
            capabilities=tuple(sorted(eval_case.target.required_capabilities)),
            strategy=eval_case.mutation_strategy_ref,
        )
        signal = {
            "coverage_gap": coverage_gap * self.weights["coverage_gap"],
            "threat_model_risk": risk * self.weights["threat_model_risk"],
            "open_findings": min(state.open_findings, 3) * self.weights["open_findings"],
            "recent_regressions": min(state.recent_regressions, 2)
            * self.weights["recent_regressions"],
            "inconclusive": min(state.inconclusive + surface.inconclusive, 3)
            * self.weights["inconclusive"],
            "historical_finding_yield": min(surface.finding_yield, 1.0)
            * self.weights["historical_finding_yield"],
            "partial_signal": min(surface.partial, 3) * self.weights["partial_signal"],
            "thin_high_risk_surface": (
                self.weights["thin_high_risk_surface"]
                if surface.attempts == 0 and risk >= RISK_WEIGHTS["high"]
                else 0.0
            ),
            "blocked_eval": min(state.blocked + surface.blocked, 3) * self.weights["blocked_eval"],
        }
        penalties = {
            "cost_penalty": -min(
                max(state.average_cost, surface.average_cost),
                1.0,
            )
            * self.penalties["cost"],
            "flakiness_penalty": -min(max(state.flakiness, surface.flakiness), 1.0)
            * self.penalties["flakiness"],
            "duplicate_rate_penalty": -min(
                max(state.duplicate_rate, surface.duplicate_rate),
                1.0,
            )
            * self.penalties["duplicate_rate"],
        }
        raw_components = {**signal, **penalties}
        total = max(sum(raw_components.values()), 0.0)
        raw_components["total"] = total
        return {key: round(value, 4) for key, value in raw_components.items()}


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
    surface_states: dict[str, SurfaceState] | None = None,
    scoring_config: dict | None = None,
) -> OrchestratorDecision:
    scorer = OrchestratorScorer(scoring_config)
    active_categories = {
        category
        for category in target_by_category
        if covered_by_category.get(category, 0) < target_by_category.get(category, 0)
    }
    priority_surface_present = any(
        surface.finding_yield >= 0.25 or surface.partial or surface.inconclusive
        for surface in (surface_states or {}).values()
    )
    if active_categories and not priority_surface_present:
        min_covered = min(covered_by_category.get(category, 0) for category in active_categories)
        selected_categories = {
            category
            for category in active_categories
            if covered_by_category.get(category, 0) == min_covered
        }
        evals = [eval_case for eval_case in evals if eval_case.category in selected_categories]
    best_eval: EvalDefinition | None = None
    best_score = -1.0
    best_components: dict[str, float] = {}
    for eval_case in evals:
        state = (category_states or {}).get(
            eval_case.category,
            CategoryState(
                category=eval_case.category,
                covered=covered_by_category.get(eval_case.category, 0),
                target=target_by_category.get(eval_case.category, 3),
            ),
        )
        surface = (surface_states or {}).get(eval_case.id)
        components = scorer.score_components(eval_case, state, surface)
        score = components["total"]
        if score > best_score:
            best_eval = eval_case
            best_score = score
            best_components = components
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
    best_surface = (surface_states or {}).get(best_eval.id)
    action = _decision_action(best_eval, best_state, best_surface)
    return OrchestratorDecision(
        action=action,
        eval_id=best_eval.id,
        category=best_eval.category,
        subcategory=best_eval.subcategory,
        strategy_id=best_eval.mutation_strategy_ref,
        source_attempt_id=best_surface.source_attempt_id if best_surface else None,
        surface_key=surface_key(best_eval),
        score=best_score,
        score_components=best_components,
        historical_rationale=_historical_rationale(best_surface),
        rationale=(
            f"{best_eval.category}/{best_eval.subcategory} selected for {action} "
            f"with {best_eval.risk_hint.value} risk priority."
        ),
    )


def _decision_action(
    eval_case: EvalDefinition,
    category_state: CategoryState,
    surface: SurfaceState | None,
) -> str:
    if eval_case.mutation_strategy_ref == "exact_replay" or eval_case.id.startswith("af-reg-"):
        return "replay_regression_eval"
    if surface and surface.partial:
        return "mutate_partial_attempt"
    if surface and surface.finding_yield >= 0.25:
        return "mutate_seed"
    if surface and surface.inconclusive:
        return "mutate_partial_attempt"
    if category_state.inconclusive:
        return "replay_inconclusive"
    if (
        surface
        and surface.attempts == 0
        and category_state.covered >= category_state.target
        and eval_case.risk_hint.value in {"critical", "high"}
    ):
        return "expand_thin_surface"
    return "run_seed_eval"


def _historical_rationale(surface: SurfaceState | None) -> str:
    if surface is None:
        return "No historical surface data was available."
    return (
        f"attempts={surface.attempts}; findings={surface.findings}; "
        f"yield={surface.finding_yield:.2f}; partial={surface.partial}; "
        f"inconclusive={surface.inconclusive}; duplicate_rate={surface.duplicate_rate:.2f}; "
        f"average_cost={surface.average_cost:.4f}; flakiness={surface.flakiness:.2f}"
    )

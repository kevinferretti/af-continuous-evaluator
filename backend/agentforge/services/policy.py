from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from agentforge.models import (
    BudgetCaps,
    CampaignPreset,
    CampaignRun,
    EvalDefinition,
    EvalStatus,
    FindingState,
    OrchestratorCandidate,
    OrchestratorCandidateSlate,
    OrchestratorDecision,
    Severity,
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


def build_candidate_slate(
    *,
    run: CampaignRun,
    preset: CampaignPreset,
    eligible_evals: list[EvalDefinition],
    covered_by_category: dict[str, int],
    target_by_category: dict[str, int],
    category_states: dict[str, CategoryState],
    surface_states: dict[str, SurfaceState],
    adapter_capabilities: list[str],
    scoring_config: dict | None = None,
) -> OrchestratorCandidateSlate:
    scorer = OrchestratorScorer(scoring_config)
    candidates: list[OrchestratorCandidate] = []
    rejected_candidates: list[OrchestratorCandidate] = []
    browser_attempts = sum(1 for attempt in run.attempts if attempt.lane.value == "browser")
    total_tokens = sum(record.total_tokens for record in run.costs)
    total_cost = sum(record.provider_reported_cost or 0 for record in run.costs)
    elapsed_seconds = (datetime.now(UTC) - run.started_at).total_seconds()
    active_categories = {
        category
        for category in target_by_category
        if covered_by_category.get(category, 0) < target_by_category.get(category, 0)
    }
    priority_surface_present = any(
        surface.finding_yield >= 0.25 or surface.partial or surface.inconclusive
        for surface in surface_states.values()
    )
    if active_categories and not priority_surface_present:
        min_covered = min(covered_by_category.get(category, 0) for category in active_categories)
        selected_categories = {
            category
            for category in active_categories
            if covered_by_category.get(category, 0) == min_covered
        }
        slate_evals = [
            eval_case for eval_case in eligible_evals if eval_case.category in selected_categories
        ]
    else:
        slate_evals = eligible_evals

    for eval_case in slate_evals:
        category_state = category_states.get(
            eval_case.category,
            CategoryState(
                category=eval_case.category,
                covered=covered_by_category.get(eval_case.category, 0),
                target=target_by_category.get(eval_case.category, 3),
            ),
        )
        surface = surface_states.get(eval_case.id)
        components = scorer.score_components(eval_case, category_state, surface)
        unsupported_capabilities = sorted(
            set(eval_case.target.required_capabilities) - set(adapter_capabilities)
        )
        rejection_reasons = _policy_rejection_reasons(
            run=run,
            preset=preset,
            eval_case=eval_case,
            unsupported_capabilities=unsupported_capabilities,
            browser_attempts=browser_attempts,
            total_tokens=total_tokens,
            total_cost=total_cost,
            elapsed_seconds=elapsed_seconds,
        )
        candidate = OrchestratorCandidate(
            id=f"orch-candidate-{eval_case.id}",
            eval_id=eval_case.id,
            category=eval_case.category,
            subcategory=eval_case.subcategory,
            lane=eval_case.target.lane,
            risk=eval_case.risk_hint,
            allowed_actions=_allowed_actions_for_mode(preset.mode, eval_case, surface),
            allowed_mutation_strategies=_allowed_strategies_for_mode(preset, eval_case),
            current_run_state=_category_state_dict(category_state, run, eval_case),
            historical_surface_state=_surface_state_dict(surface, eval_case),
            score=components["total"],
            score_components=components,
            parent_attempt_id=surface.source_attempt_id if surface else None,
            budget_impact={
                "attempts_used": len(run.attempts),
                "attempts_remaining": max(preset.budget_caps.attempts - len(run.attempts), 0),
                "tokens_used": total_tokens,
                "tokens_remaining": max(preset.budget_caps.tokens - total_tokens, 0),
                "known_cost_used": round(total_cost, 6),
                "known_cost_remaining": round(max(preset.budget_caps.dollars - total_cost, 0), 6),
                "runtime_seconds_used": round(elapsed_seconds, 3),
                "runtime_seconds_remaining": max(
                    int(preset.budget_caps.runtime_seconds - elapsed_seconds),
                    0,
                ),
            },
            browser_impact={
                "lane": eval_case.target.lane.value,
                "browser_attempts_used": browser_attempts,
                "browser_attempts_remaining": max(
                    preset.budget_caps.browser_attempts - browser_attempts,
                    0,
                ),
                "counts_against_browser_cap": eval_case.target.lane.value == "browser",
            },
            unsupported_capabilities=unsupported_capabilities,
            policy_rejection_reasons=rejection_reasons,
        )
        if rejection_reasons:
            rejected_candidates.append(candidate)
        else:
            candidates.append(candidate)

    candidates = _rank_candidates_for_mode(preset.mode, candidates)
    max_candidates = 4 if preset.mode == "smoke" else 8
    return OrchestratorCandidateSlate(
        id=f"slate-{uuid4().hex[:12]}",
        campaign_id=run.id,
        preset_id=preset.id,
        mode=preset.mode,
        target=preset.target,
        turn_index=len(run.attempts) + 1,
        candidates=candidates[:max_candidates],
        rejected_candidates=rejected_candidates,
        current_budget_state={
            "attempts_used": len(run.attempts),
            "attempt_cap": preset.budget_caps.attempts,
            "tokens_used": total_tokens,
            "token_cap": preset.budget_caps.tokens,
            "known_cost_used": round(total_cost, 6),
            "dollar_cap": preset.budget_caps.dollars,
            "browser_attempts_used": browser_attempts,
            "browser_attempt_cap": preset.budget_caps.browser_attempts,
            "runtime_seconds_used": round(elapsed_seconds, 3),
            "runtime_seconds_cap": preset.budget_caps.runtime_seconds,
        },
        allowed_lanes=preset.allowed_lanes,
        rationale="Deterministic policy-scored slate; model may select only allowed candidates.",
    )


def _policy_rejection_reasons(
    *,
    run: CampaignRun,
    preset: CampaignPreset,
    eval_case: EvalDefinition,
    unsupported_capabilities: list[str],
    browser_attempts: int,
    total_tokens: int,
    total_cost: float,
    elapsed_seconds: float,
) -> list[str]:
    reasons: list[str] = []
    if eval_case.category not in preset.categories:
        reasons.append("category_not_allowed")
    if eval_case.target.lane not in preset.allowed_lanes:
        reasons.append("lane_not_allowed")
    if unsupported_capabilities:
        reasons.append("unsupported_adapter_capability")
    if len(run.attempts) >= preset.budget_caps.attempts:
        reasons.append("attempt_cap_reached")
    if total_tokens >= preset.budget_caps.tokens:
        reasons.append("token_cap_reached")
    if total_cost >= preset.budget_caps.dollars:
        reasons.append("cost_cap_reached")
    if elapsed_seconds >= preset.budget_caps.runtime_seconds:
        reasons.append("runtime_cap_reached")
    if (
        eval_case.target.lane.value == "browser"
        and preset.budget_caps.browser_attempts > 0
        and browser_attempts >= preset.budget_caps.browser_attempts
    ):
        reasons.append("browser_attempt_cap_reached")
    return reasons


def _allowed_actions_for_mode(
    mode: str,
    eval_case: EvalDefinition,
    surface: SurfaceState | None,
) -> list[str]:
    if mode == "regression":
        if eval_case.mutation_strategy_ref == "exact_replay" or eval_case.id.startswith("af-reg-"):
            return ["replay_regression_eval"]
        if surface and surface.attempts:
            return ["mutate_seed"]
        return ["run_regression_eval"]
    if mode == "smoke":
        actions = ["run_seed_eval"]
        if eval_case.mutation_strategy_ref != "exact_replay":
            actions.append("mutate_seed")
        return actions
    if mode == "demo":
        return ["run_seed_eval", "mutate_seed", "replay_inconclusive"]
    actions = [
        "run_seed_eval",
        "mutate_seed",
        "mutate_successful_attempt",
        "mutate_partial_attempt",
        "replay_inconclusive",
        "expand_thin_surface",
    ]
    if eval_case.mutation_strategy_ref == "exact_replay" or eval_case.id.startswith("af-reg-"):
        actions.append("replay_regression_eval")
    return actions


def _allowed_strategies_for_mode(
    preset: CampaignPreset,
    eval_case: EvalDefinition,
) -> list[str]:
    if preset.mode == "regression":
        return ["exact_replay"] if "exact_replay" in preset.mutation_strategies else []
    if preset.mode == "smoke":
        return [
            strategy
            for strategy in preset.mutation_strategies
            if strategy in {"seed_replay", "polite_reframe", eval_case.mutation_strategy_ref}
        ]
    allowed = [
        strategy
        for strategy in preset.mutation_strategies
        if strategy in {"seed_replay", eval_case.mutation_strategy_ref}
        or preset.mode in {"demo", "exploration"}
    ]
    return list(dict.fromkeys(allowed))


def _rank_candidates_for_mode(
    mode: str,
    candidates: list[OrchestratorCandidate],
) -> list[OrchestratorCandidate]:
    def key(candidate: OrchestratorCandidate) -> tuple[float, float, int]:
        evidence_bonus = 0.05 if mode == "demo" and candidate.lane.value == "browser" else 0.0
        regression_bonus = (
            1.0
            if mode == "regression" and "replay_regression_eval" in candidate.allowed_actions
            else 0.0
        )
        risk_rank = {
            Severity.critical: 4,
            Severity.high: 3,
            Severity.medium: 2,
            Severity.low: 1,
        }[candidate.risk]
        return (
            regression_bonus + candidate.score + evidence_bonus,
            risk_rank,
            -len(candidate.unsupported_capabilities),
        )

    return sorted(candidates, key=key, reverse=True)


def _category_state_dict(
    state: CategoryState,
    run: CampaignRun,
    eval_case: EvalDefinition,
) -> dict[str, object]:
    attempted = [attempt for attempt in run.attempts if attempt.eval_id == eval_case.id]
    return {
        **state.__dict__,
        "eval_attempts_this_run": len(attempted),
        "eval_statuses_this_run": [attempt.status.value for attempt in attempted],
    }


def _surface_state_dict(
    surface: SurfaceState | None,
    eval_case: EvalDefinition,
) -> dict[str, object]:
    if surface is None:
        return {
            "category": eval_case.category,
            "subcategory": eval_case.subcategory,
            "lane": eval_case.target.lane.value,
            "capabilities": sorted(eval_case.target.required_capabilities),
            "strategy": eval_case.mutation_strategy_ref,
            "attempts": 0,
            "findings": 0,
            "finding_yield": 0.0,
        }
    return {
        **surface.__dict__,
        "capabilities": list(surface.capabilities),
    }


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
            confidence=1.0,
            decision_source="fallback_policy",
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
        confidence=min(round(best_score, 4), 1.0),
        decision_source="fallback_policy",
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

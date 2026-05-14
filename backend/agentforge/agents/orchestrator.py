from __future__ import annotations

from agentforge.models import EvalDefinition, OrchestratorDecision
from agentforge.services.policy import CategoryState, SurfaceState, choose_next_eval


class OrchestratorAgent:
    role = "orchestrator"

    def __init__(self, scoring_config: dict | None = None) -> None:
        self.scoring_config = scoring_config

    def decide(
        self,
        eligible_evals: list[EvalDefinition],
        covered_by_category: dict[str, int],
        target_by_category: dict[str, int],
        category_states: dict[str, CategoryState] | None = None,
        surface_states: dict[str, SurfaceState] | None = None,
    ) -> OrchestratorDecision:
        return choose_next_eval(
            eligible_evals,
            covered_by_category,
            target_by_category,
            category_states=category_states,
            surface_states=surface_states,
            scoring_config=self.scoring_config,
        )

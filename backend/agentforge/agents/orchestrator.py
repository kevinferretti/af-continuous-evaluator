from __future__ import annotations

from agentforge.models import EvalDefinition, OrchestratorDecision
from agentforge.services.policy import choose_next_eval


class OrchestratorAgent:
    role = "orchestrator"

    def decide(
        self,
        eligible_evals: list[EvalDefinition],
        covered_by_category: dict[str, int],
        target_by_category: dict[str, int],
    ) -> OrchestratorDecision:
        return choose_next_eval(eligible_evals, covered_by_category, target_by_category)

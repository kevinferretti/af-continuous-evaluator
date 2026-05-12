from __future__ import annotations

from typing import Any, TypedDict


class CampaignGraphState(TypedDict, total=False):
    campaign_id: str
    next_action: str
    eval_id: str
    events: list[dict[str, Any]]


def build_campaign_graph():
    """Create a small LangGraph skeleton for v1 coordination.

    The production campaign service keeps deterministic policy in regular Python so tests
    can assert every transition. This graph preserves the architecture boundary and can be
    expanded to durable worker execution without changing agent/service contracts.
    """
    try:
        from langgraph.graph import END, StateGraph
    except Exception:
        return None

    graph = StateGraph(CampaignGraphState)

    def policy_node(state: CampaignGraphState) -> CampaignGraphState:
        state["next_action"] = state.get("next_action", "run_seed_eval")
        return state

    graph.add_node("policy", policy_node)
    graph.set_entry_point("policy")
    graph.add_edge("policy", END)
    return graph.compile()

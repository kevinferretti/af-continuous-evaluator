from __future__ import annotations

from typing import Any, TypedDict

from agentforge.models import CampaignRun


class CampaignGraphState(TypedDict, total=False):
    service: Any
    preset_id: str
    execution_mode: str
    campaign_id: str
    next_action: str
    eval_id: str
    events: list[dict[str, Any]]
    run: CampaignRun


def build_campaign_graph():
    """Create the LangGraph entrypoint used by campaign execution."""
    try:
        from langgraph.graph import END, StateGraph
    except Exception:
        return None

    graph = StateGraph(CampaignGraphState)

    def load_preset_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        preset = service.preset_by_id(state.get("preset_id", "smoke-openemr-v1"))
        return {
            **state,
            "preset_id": preset.id,
            "execution_mode": service.execution_mode,
            "next_action": "execute_campaign",
        }

    def execute_campaign_node(state: CampaignGraphState) -> CampaignGraphState:
        service = state["service"]
        run = service._run_campaign(
            state.get("preset_id", "smoke-openemr-v1"),
            run=state.get("run"),
        )
        return {
            **state,
            "run": run,
            "campaign_id": run.id,
            "next_action": "completed",
        }

    graph.add_node("load_preset", load_preset_node)
    graph.add_node("execute_campaign", execute_campaign_node)
    graph.set_entry_point("load_preset")
    graph.add_edge("load_preset", "execute_campaign")
    graph.add_edge("execute_campaign", END)
    return graph.compile()

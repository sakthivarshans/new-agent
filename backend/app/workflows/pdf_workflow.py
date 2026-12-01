"""LangGraph workflow: START -> brain -> (tools -> brain)* -> finalize -> END.

The Brain (LLM) decides at every step whether to call a tool (agent) or to answer. Conditional
routing, shared state and tool execution are real graph nodes/edges, not a monolithic function."""
from __future__ import annotations

import operator
from typing import Annotated, Any, Callable, Optional, TypedDict

from langgraph.graph import END, START, StateGraph


class AgentState(TypedDict, total=False):
    conversation_id: str
    user_message: str
    document_id: Optional[str]
    document_path: Optional[str]
    task_type: str  # "chat" until a tool sets e.g. "pdf_extraction"
    current_agent: str
    execution_status: str
    total_pages: int
    processed_pages: int
    extraction_id: Optional[str]
    extracted_records: list
    validation_results: Optional[dict]
    output_file: Optional[dict]
    errors: Annotated[list, operator.add]
    final_response: str
    result: Optional[dict]
    # engine internals
    messages: Annotated[list, operator.add]
    steps: int
    halt: bool
    llm_error: Optional[dict]


def route_after_brain(max_steps: int) -> Callable[[AgentState], str]:
    def route(state: AgentState) -> str:
        if state.get("halt"):
            return "finalize"
        last = state["messages"][-1] if state.get("messages") else {}
        if last.get("tool_calls") and state.get("steps", 0) < max_steps:
            return "tools"
        return "finalize"
    return route


def build_graph(brain_node: Callable, tools_node: Callable, finalize_node: Callable, max_steps: int):
    g = StateGraph(AgentState)
    g.add_node("brain", brain_node)
    g.add_node("tools", tools_node)
    g.add_node("finalize", finalize_node)
    g.add_edge(START, "brain")
    g.add_conditional_edges("brain", route_after_brain(max_steps), {"tools": "tools", "finalize": "finalize"})
    g.add_edge("tools", "brain")
    g.add_edge("finalize", END)
    return g.compile()

"""LangGraph agent (COPILOT_SPEC 8): agent <-> tools loop with a tool-call cap.

The output guardrail runs in the API layer on the final answer, so the PT never sees unchecked
text. `pt_id` travels in `config["configurable"]`, which tools read and the model never sees.
"""

from functools import lru_cache
from typing import Annotated, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, SystemMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode

from app.config import get_settings
from app.copilot.prompts import SYSTEM_PROMPT
from app.copilot.tools import TOOLS


class State(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    tool_calls_used: int


def get_chat_model() -> BaseChatModel:
    """The single swap point for the copilot's model (provider/model from env)."""
    s = get_settings()
    if s.llm_provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=s.llm_model, api_key=s.openai_api_key or None, timeout=25, max_retries=1
        )
    raise RuntimeError(f"Copilot provider {s.llm_provider!r} is not configured")


def build_graph(model: BaseChatModel, checkpointer=None):
    max_calls = get_settings().copilot_max_tool_calls
    bound = model.bind_tools(TOOLS)

    def agent(state: State) -> dict:
        used = state.get("tool_calls_used", 0)
        msgs = [SystemMessage(SYSTEM_PROMPT), *state["messages"]]
        if used >= max_calls:
            # Out of tool budget: answer from what we already have.
            reply = model.invoke(
                msgs + [SystemMessage("Tool limit reached. Answer now from the results above.")]
            )
            return {"messages": [AIMessage(content=reply.content)]}
        return {"messages": [bound.invoke(msgs)]}

    def route(state: State) -> str:
        last = state["messages"][-1]
        return "tools" if isinstance(last, AIMessage) and last.tool_calls else END

    tool_node = ToolNode(TOOLS)

    def tools(state: State, config) -> dict:
        n = len(state["messages"][-1].tool_calls)
        out = tool_node.invoke(state, config)
        return {**out, "tool_calls_used": state.get("tool_calls_used", 0) + n}

    g = StateGraph(State)
    g.add_node("agent", agent)
    g.add_node("tools", tools)
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", route, {"tools": "tools", END: END})
    g.add_edge("tools", "agent")
    return g.compile(checkpointer=checkpointer)


_saver = InMemorySaver()


@lru_cache
def default_graph():
    return build_graph(get_chat_model(), checkpointer=_saver)


def saver() -> InMemorySaver:
    return _saver

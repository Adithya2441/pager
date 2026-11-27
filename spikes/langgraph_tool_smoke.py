"""P0 smoke test: LangGraph agent loop with one tool on the configured provider.

Run: LLM_PROVIDER=ollama uv run python -m spikes.langgraph_tool_smoke
"""

from __future__ import annotations

import time

from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent

from common.llm import langchain_chat_model, resolve


@tool
def get_service_health(service: str) -> dict:
    """Return the health status of a service."""
    return {"service": service, "status": "unhealthy" if service == "payments-api" else "healthy"}


def main() -> None:
    print("provider:", resolve("commander"))
    agent = create_react_agent(langchain_chat_model("commander"), [get_service_health])
    t0 = time.perf_counter()
    out = agent.invoke({"messages": [HumanMessage("Is payments-api healthy? Use the tool.")]})
    calls = [tc["name"] for m in out["messages"] for tc in getattr(m, "tool_calls", []) or []]
    print(f"tool calls: {calls}  ({time.perf_counter() - t0:.1f}s)")
    print("answer:", out["messages"][-1].content[-300:])
    assert "get_service_health" in calls, "model did not call the tool"


if __name__ == "__main__":
    main()

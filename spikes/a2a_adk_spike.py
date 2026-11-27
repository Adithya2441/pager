"""P0 spike: an ADK agent served over A2A, called by an a2a-sdk client.

Proves the riskiest integration on day 1: agent-card discovery, message/send, the task
lifecycle and a tool call on the remote side. Run: uv run python spikes/a2a_adk_spike.py
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid

import httpx
import uvicorn
from a2a.client import ClientConfig, create_client
from a2a.helpers import get_artifact_text, new_text_message
from a2a.types import Role, SendMessageRequest
from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.agents import LlmAgent
from google.protobuf.json_format import MessageToDict

from common.llm import adk_model, resolve

PORT = 8765


def get_error_rate(service: str) -> dict:
    """Return the current HTTP 5xx error rate for a service."""
    rates = {"payments-api": 0.42, "orders-api": 0.01}
    return {"service": service, "error_rate_5xx": rates.get(service, 0.0)}


def build_app():
    agent = LlmAgent(
        name="analyst_spike",
        model=adk_model("analyst"),
        description="Reads service metrics and reports anomalies.",
        instruction="Use get_error_rate for the service you are asked about. Answer in one sentence.",
        tools=[get_error_rate],
    )
    return to_a2a(agent, host="localhost", port=PORT)


def serve():
    uvicorn.run(build_app(), host="127.0.0.1", port=PORT, log_level="warning")


async def main() -> None:
    print("provider:", resolve("analyst"))
    threading.Thread(target=serve, daemon=True).start()
    for _ in range(50):
        try:
            httpx.get(f"http://127.0.0.1:{PORT}/.well-known/agent-card.json", timeout=1)
            break
        except httpx.HTTPError:
            time.sleep(0.2)

    card = httpx.get(f"http://127.0.0.1:{PORT}/.well-known/agent-card.json").json()
    print("agent card:", json.dumps({k: card[k] for k in ("name", "skills") if k in card})[:400])

    config = ClientConfig(httpx_client=httpx.AsyncClient(timeout=httpx.Timeout(300.0)))
    client = await create_client(f"http://127.0.0.1:{PORT}", client_config=config)
    msg = new_text_message("What is the 5xx error rate of payments-api?", role=Role.ROLE_USER)
    msg.message_id = str(uuid.uuid4())
    t0 = time.perf_counter()
    async for event in client.send_message(SendMessageRequest(message=msg)):
        kind = event.WhichOneof("payload")
        print(f"[{time.perf_counter() - t0:5.1f}s] event:", kind)
        if kind == "task":
            print("  task state:", MessageToDict(event.task.status).get("state"))
            for art in event.task.artifacts:
                print("  artifact:", get_artifact_text(art))
        elif kind == "status_update":
            print("  state:", MessageToDict(event.status_update.status).get("state"))
        elif kind == "artifact_update":
            print("  artifact:", get_artifact_text(event.artifact_update.artifact))
        elif kind == "message":
            print("  message:", MessageToDict(event.message))
    await client.close()


if __name__ == "__main__":
    asyncio.run(main())

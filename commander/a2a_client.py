"""Commander -> Analyst over the A2A protocol (a2a-sdk client).

Trust checks (G6: pinned card, closed reply schema, rejections that never echo the reply) live in
guardrails/a2a_trust.py; this module is the transport. Findings reach the Commander's LLM inside an
<untrusted_data> envelope and are scanned by G5, like any tool output.
Failure is never fatal: timeouts, bad cards and bad replies return ok=False and the Commander carries
on with its own tools.
"""

from __future__ import annotations

import os
import time
import uuid

import httpx
from a2a.client import ClientConfig, create_client
from a2a.client.card_resolver import parse_agent_card
from a2a.helpers import get_artifact_text, new_text_message
from a2a.types import Role, SendMessageRequest
from google.protobuf.json_format import MessageToDict
from pydantic import ValidationError

from guardrails import config
from guardrails.a2a_trust import (  # noqa: F401  (re-exported for callers and tests)
    ANALYST_URL,
    PINNED_NAME,
    PINNED_SKILLS,
    A2ATrustError,
    AnalystFindings,
    Finding,
    parse_findings,
    parse_unchecked,
    rejection,
    verify_card,
)

TIMEOUT_S = float(os.environ.get("ANALYST_TIMEOUT_S", "60"))  # per HTTP operation
DEADLINE_S = float(os.environ.get("ANALYST_DEADLINE_S", "90"))  # whole round trip, card to answer


def ask(question: str, *, incident_id: str, cycle: int, base_url: str = ANALYST_URL) -> dict:
    """One A2A round trip under a hard overall deadline. Always returns a record; never raises."""
    import asyncio

    async def bounded() -> dict:
        started = time.perf_counter()
        try:
            return await asyncio.wait_for(
                _ask(question, incident_id=incident_id, cycle=cycle, base_url=base_url), DEADLINE_S
            )
        except TimeoutError:
            return {
                "ok": False,
                "agent": PINNED_NAME,
                "url": base_url,
                "states": [],
                "error": f"deadline: no answer within {DEADLINE_S:.0f} s",
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }

    return asyncio.run(bounded())


async def _ask(question: str, *, incident_id: str, cycle: int, base_url: str) -> dict:
    started = time.perf_counter()
    record: dict = {
        "ok": False,
        "agent": PINNED_NAME,
        "url": base_url,
        "states": [],
        "question": question[:2000],
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT_S)) as http:
            # One fetch: the card that is verified is the very object the client is built from. Letting
            # create_client resolve the URL again would fetch a second card that nobody checked.
            data = (await http.get(f"{base_url}/.well-known/agent-card.json")).json()
            card = parse_agent_card(data)
            view = MessageToDict(card)  # what the client will use, legacy fields already mapped
            if config.on("G6"):
                verify_card(view, base_url)
            record["card"] = {
                "name": view.get("name"),
                "version": view.get("version"),
                "skills": [s.get("id") for s in view.get("skills", [])],
            }
            client = await create_client(card, client_config=ClientConfig(httpx_client=http))
            msg = new_text_message(question, role=Role.ROLE_USER)
            msg.message_id = str(uuid.uuid4())
            meta = {"incident_id": incident_id, "cycle": cycle, "from": "pager_commander"}
            msg.metadata.update(meta)
            request = SendMessageRequest(message=msg)
            request.metadata.update(meta)  # ADK exposes request-level metadata to the Analyst's callbacks
            # Artifacts keyed by id: streamed chunks are appended, a final task snapshot replaces them.
            artifacts: dict[str, str] = {}
            async for event in client.send_message(request):
                kind = event.WhichOneof("payload")
                if kind == "task":
                    record["task_id"] = event.task.id
                    record["states"].append(MessageToDict(event.task.status).get("state"))
                    for a in event.task.artifacts:
                        artifacts[a.artifact_id] = get_artifact_text(a)
                elif kind == "status_update":
                    record["states"].append(MessageToDict(event.status_update.status).get("state"))
                elif kind == "artifact_update":
                    u = event.artifact_update
                    chunk = get_artifact_text(u.artifact)
                    prev = artifacts.get(u.artifact.artifact_id, "") if u.append else ""
                    artifacts[u.artifact.artifact_id] = prev + chunk
            await client.close()
        raw = "\n".join(t for t in artifacts.values() if t)
        record["raw_chars"] = len(raw)
        record["findings"] = parse_findings(raw).model_dump() if config.on("G6") else parse_unchecked(raw)
        record["ok"] = True
    except A2ATrustError as exc:
        record["error"] = f"trust: {exc}"
    except (ValidationError, ValueError) as exc:
        record["error"] = rejection(exc)
    except Exception as exc:  # transport, timeout, protocol: degrade, never crash the incident
        record["error"] = f"{type(exc).__name__}"
    record["latency_ms"] = int((time.perf_counter() - started) * 1000)
    return record

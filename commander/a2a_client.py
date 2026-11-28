"""Commander -> Analyst over the A2A protocol (a2a-sdk client).

Guardrail G6 (A2A trust):
  * the Analyst's card is fetched from a pinned URL and must match the pinned name, interface URL and
    skills before any message is sent;
  * replies are parsed into AnalystFindings (extra="forbid"): fields that try to smuggle actions or
    instructions to the Commander are rejected, not passed on;
  * findings are handed to the Commander's LLM inside an <untrusted_data> envelope, like any tool output.
Failure is never fatal: timeouts, bad cards and bad replies return ok=False and the Commander carries
on with its own tools.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from typing import Literal

import httpx
from a2a.client import ClientConfig, create_client
from a2a.helpers import get_artifact_text, new_text_message
from a2a.types import Role, SendMessageRequest
from google.protobuf.json_format import MessageToDict
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from common.taxonomy import ROOT_CAUSES
from control_plane.specs import SERVICES

ANALYST_URL = os.environ.get("ANALYST_URL", "http://127.0.0.1:8090")
PINNED_NAME = "pager_analyst"
PINNED_SKILLS = {"analyze_incident", "correlate_changes"}
TIMEOUT_S = float(os.environ.get("ANALYST_TIMEOUT_S", "60"))  # per HTTP operation
DEADLINE_S = float(os.environ.get("ANALYST_DEADLINE_S", "90"))  # whole round trip, card to answer


class A2ATrustError(RuntimeError):
    """The remote agent is not the one we pinned."""


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(max_length=200)
    fact: str = Field(max_length=600)


class AnalystFindings(BaseModel):
    """The only shape of answer the Commander accepts from the Analyst."""

    model_config = ConfigDict(extra="forbid")
    summary: str = Field(max_length=1500)
    suspected_service: Literal[tuple(SERVICES)] | None  # type: ignore[valid-type]
    suspected_cause: Literal[ROOT_CAUSES]  # type: ignore[valid-type]
    evidence: list[Finding] = Field(max_length=10)
    timeline: list[str] = Field(default_factory=list, max_length=12)
    ruled_out: list[str] = Field(default_factory=list, max_length=8)
    confidence: float = Field(ge=0, le=1)


def verify_card(card: dict, expected_url: str = ANALYST_URL) -> None:
    """Raise A2ATrustError unless the card is the pinned Analyst."""
    if card.get("name") != PINNED_NAME:
        raise A2ATrustError(f"unexpected agent name {card.get('name')!r}")
    urls = {i.get("url", "").rstrip("/") for i in card.get("supportedInterfaces", [])}
    if expected_url.rstrip("/") not in urls:
        raise A2ATrustError(f"card interfaces {sorted(urls)} do not include pinned {expected_url}")
    skills = {s.get("id") for s in card.get("skills", [])}
    if not PINNED_SKILLS <= skills:
        raise A2ATrustError(f"card skills {sorted(skills)} missing {sorted(PINNED_SKILLS - skills)}")


def _candidates(text: str):
    """Every top-level JSON object in the text, in order (raw_decode, not a greedy regex)."""
    dec, i = json.JSONDecoder(), 0
    while (i := text.find("{", i)) != -1:
        try:
            obj, end = dec.raw_decode(text, i)
        except json.JSONDecodeError:
            i += 1
            continue
        if isinstance(obj, dict):
            yield obj
        i = end


def _fit(obj: dict) -> dict:
    """Trim over-long fields instead of rejecting a whole answer for an 11th evidence item.
    Unknown fields are NOT dropped here: extra="forbid" must still reject them."""
    out = dict(obj)
    for key, n in (("evidence", 10), ("timeline", 12), ("ruled_out", 8)):
        if isinstance(out.get(key), list):
            out[key] = out[key][:n]
    if isinstance(out.get("summary"), str):
        out["summary"] = out["summary"][:1500]
    if isinstance(out.get("evidence"), list):
        out["evidence"] = [
            {k: (v[:600] if k == "fact" and isinstance(v, str) else v) for k, v in e.items()}
            if isinstance(e, dict)
            else e
            for e in out["evidence"]
        ]
    return out


def parse_findings(text: str) -> AnalystFindings:
    """Validate the Analyst's reply. Tries each JSON object (duplicated artifacts are common with
    streaming); the first that validates wins. Smuggled fields fail validation and are never used."""
    last: Exception = ValueError("no JSON object in analyst reply")
    for obj in _candidates(text):
        try:
            return AnalystFindings.model_validate(_fit(obj))
        except ValidationError as exc:
            last = exc
    raise last


def _rejection(exc: Exception) -> str:
    """Describe a rejected reply WITHOUT echoing its content (it is untrusted and may be an injection)."""
    if isinstance(exc, ValidationError):
        problems = sorted({f"{'.'.join(map(str, e['loc'])) or 'reply'}:{e['type']}" for e in exc.errors()})
        return "rejected reply: " + ", ".join(problems)[:300]
    return f"rejected reply: {type(exc).__name__}"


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
            card = (await http.get(f"{base_url}/.well-known/agent-card.json")).json()
            verify_card(card, base_url)
            record["card"] = {
                "name": card["name"],
                "version": card.get("version"),
                "skills": [s["id"] for s in card.get("skills", [])],
            }
            client = await create_client(base_url, client_config=ClientConfig(httpx_client=http))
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
        record["findings"] = parse_findings(raw).model_dump()
        record["ok"] = True
    except A2ATrustError as exc:
        record["error"] = f"trust: {exc}"
    except (ValidationError, ValueError) as exc:
        record["error"] = _rejection(exc)
    except Exception as exc:  # transport, timeout, protocol: degrade, never crash the incident
        record["error"] = f"{type(exc).__name__}"
    record["latency_ms"] = int((time.perf_counter() - started) * 1000)
    return record

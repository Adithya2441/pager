"""On-call dashboard: live incident timeline (SSE) and the approval card. The only approval surface.

The dashboard holds the approval HMAC key; nothing else on the agent side does. When the on-call human
approves (or modifies, then approves) an action, the dashboard mints a token bound to that exact action
(control_plane/approvals.py) and hands the decision to the Commander, which carries the token to the
control plane. Deny needs a reason, which the Commander's next cycle plans around.

Access: HTTP Basic auth for one operator account (OPERATOR_USER / OPERATOR_PASSWORD); the user name
is recorded as the approver. State-changing requests also need the X-Pager-CSRF header, which a
cross-site form cannot send, and a same-origin Origin header when one is present. Every call to the
Commander carries its API token (x-pager-token, COMMANDER_API_TOKEN); the control plane never sees it.

  uv run uvicorn dashboard.app:app --port 8000
"""

from __future__ import annotations

import asyncio
import hmac
import json
import os
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from control_plane import approvals

COMMANDER_URL = os.environ.get("COMMANDER_URL", "http://127.0.0.1:8080")
CONTROL_PLANE_URL = os.environ.get("CONTROL_PLANE_URL", "http://127.0.0.1:7070")
STATIC = Path(__file__).parent / "static"
POLL_S = 1.0

app = FastAPI(title="pager dashboard", docs_url=None, redoc_url=None, openapi_url=None)
basic = HTTPBasic(realm="pager on-call")


def operator(creds: Annotated[HTTPBasicCredentials, Depends(basic)]) -> str:
    user = os.environ.get("OPERATOR_USER", "oncall")
    password = os.environ.get("OPERATOR_PASSWORD", "")
    if len(password) < 12:  # fail closed: no usable password configured
        raise HTTPException(503, "OPERATOR_PASSWORD is not configured")
    ok = hmac.compare_digest(creds.username.encode(), user.encode()) & hmac.compare_digest(
        creds.password.encode(), password.encode()
    )
    if not ok:
        challenge = {"WWW-Authenticate": 'Basic realm="pager on-call"'}
        raise HTTPException(401, "bad credentials", headers=challenge)
    return creds.username


Operator = Annotated[str, Depends(operator)]  # the signed-in on-call user, recorded as the approver


def same_origin(request: Request) -> None:
    if request.headers.get("x-pager-csrf") != "1":
        raise HTTPException(403, "missing X-Pager-CSRF header")
    origin = request.headers.get("origin")
    if origin and origin.split("://", 1)[-1] != request.headers.get("host"):
        raise HTTPException(403, "cross-origin request refused")


def _client(base: str) -> httpx.AsyncClient:
    """A client for one backend; only the Commander's gets the Commander's API token."""
    headers = {"x-pager-token": os.environ.get("COMMANDER_API_TOKEN", "")} if base == COMMANDER_URL else {}
    return httpx.AsyncClient(base_url=base, timeout=15.0, headers=headers)


async def _get(base: str, path: str, **params) -> dict:
    async with _client(base) as c:
        r = await c.get(path, params=params)
    if r.status_code >= 400:
        raise HTTPException(r.status_code, r.text[:300])
    return r.json()


async def _post(base: str, path: str, body: dict) -> httpx.Response:
    async with _client(base) as c:
        return await c.post(path, json=body)


@app.get("/")
def index(_: Operator):
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/me")
def me(user: Operator):
    return {"user": user}


@app.get("/api/incidents")
async def incidents(_: Operator):
    return await _get(COMMANDER_URL, "/incidents", limit=30)


@app.get("/api/incidents/{incident_id}")
async def incident(incident_id: str, _: Operator):
    inc = await _get(COMMANDER_URL, f"/incidents/{incident_id}")
    inc["pending"] = (await _get(COMMANDER_URL, f"/incidents/{incident_id}/approval"))["pending"]
    return inc


@app.get("/api/approvals")
async def approval_log(_: Operator):
    return await _get(CONTROL_PLANE_URL, "/approvals/log", limit=50)


@app.get("/api/incidents/{incident_id}/stream")
async def stream(incident_id: str, request: Request, _: Operator):
    """SSE: new trace events, status changes and the pending approval, until the incident closes."""

    async def gen():
        # One client per stream; a cursor so each poll returns only new events; the pending approval
        # (which loads the checkpoint) is re-read only when something happened.
        cursor, last_state, pending, polls = 0, None, None, 0
        async with _client(COMMANDER_URL) as c:
            while not await request.is_disconnected():
                try:
                    r = await c.get(f"/incidents/{incident_id}", params={"after_id": cursor})
                    r.raise_for_status()
                    inc = r.json()
                    if inc["events"] or polls % 10 == 0:
                        pending = (await c.get(f"/incidents/{incident_id}/approval")).json()["pending"]
                except (httpx.HTTPError, ValueError, KeyError) as exc:
                    yield f"event: error\ndata: {json.dumps({'detail': type(exc).__name__})}\n\n"
                    await asyncio.sleep(POLL_S * 3)
                    continue
                polls += 1
                for ev in inc["events"]:
                    yield f"event: trace\ndata: {json.dumps(ev, default=str)}\n\n"
                    cursor = max(cursor, ev["id"])
                state = {"status": inc["status"], "pending": pending, "llm": inc.get("llm")}
                if state != last_state:
                    yield f"event: state\ndata: {json.dumps(state, default=str)}\n\n"
                    last_state = state
                if inc["status"] != "open":
                    return
                await asyncio.sleep(POLL_S)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


EDITABLE = ("action", "service", "key", "value", "replicas")  # what ProposedAction (and execute) carries


class DecideRequest(BaseModel):
    approval_id: str = Field(max_length=64)
    decision: str = Field(pattern="^(approve|modify|deny)$")
    note: str = Field("", max_length=500)
    action: dict | None = None  # modify only: the edited action


@app.post("/api/incidents/{incident_id}/decide", dependencies=[Depends(same_origin)])
async def decide(incident_id: str, req: DecideRequest, user: Operator):
    pending = (await _get(COMMANDER_URL, f"/incidents/{incident_id}/approval"))["pending"]
    if pending is None or pending["approval_id"] != req.approval_id:
        raise HTTPException(409, "no such pending approval (already decided, or superseded)")
    body = {"approval_id": req.approval_id, "decision": req.decision, "by": user, "note": req.note}
    if req.decision == "deny":
        if not req.note.strip():
            raise HTTPException(422, "a denial needs a reason; the agent plans its next step around it")
    else:
        action = pending["card"]["action"] if req.decision == "approve" else (req.action or {})
        if req.decision == "modify":
            extra = set(action) - set(EDITABLE)
            if extra:  # e.g. to_rev: the Commander would not send it, so the token would never match
                raise HTTPException(422, f"fields not editable here: {sorted(extra)}")
            if not action.get("action"):
                raise HTTPException(422, "modify needs the edited action")
        action = approvals.canonical(action)
        key = approvals.key_from_env()
        if key is None:
            raise HTTPException(503, "APPROVAL_HMAC_KEY is not configured")
        body["token"] = approvals.mint(
            key=key, incident_id=incident_id, approval_id=req.approval_id, action=action, by=user
        )
        body["action"] = action
    r = await _post(COMMANDER_URL, f"/incidents/{incident_id}/resume", body)
    if r.status_code >= 400:
        raise HTTPException(r.status_code, r.text[:300])
    return {"ok": True, "decision": req.decision, "by": user}

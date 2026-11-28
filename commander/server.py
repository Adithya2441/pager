"""Commander service: receives monitor alerts and runs one incident at a time.

POST /alerts                      webhook from the control plane monitor
POST /incidents                   start an incident manually (body = trigger)
GET  /incidents                   recent incidents
GET  /incidents/{id}              one incident with its event trace and LLM usage
GET  /incidents/{id}/approval     the decision this incident is waiting for (from the checkpoint), or null
POST /incidents/{id}/resume       answer it (called by the dashboard, which mints the approval token)

One incident at a time: while one is open, including while it waits for a human, new alerts attach to
it. State lives in the Postgres checkpointer, so on startup open incidents are resumed, not lost: one
waiting for approval keeps waiting, one interrupted mid-step continues from its last checkpoint.
A request nobody answers within APPROVAL_TIMEOUT_S expires: the incident escalates (no action is taken)
and the Commander is free for the next alert.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from commander import db, graph
from guardrails import allowlist
from guardrails import config as guardrails
from rag import ingest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("commander")
_running = threading.Lock()  # held while a graph invocation runs (start, resume, or crash recovery)
_opening = threading.Lock()  # makes "is an incident open? if not, open one" atomic
APPROVAL_TIMEOUT_S = float(os.environ.get("APPROVAL_TIMEOUT_S", "900"))
WATCHDOG_S = 15.0


def _run(fn, incident_id: str, *args) -> None:
    try:
        out = fn(incident_id, *args)
        log.info("incident %s: %s", incident_id, out["status"])
    except Exception:
        log.exception("incident %s failed", incident_id)
    finally:
        _running.release()


def _spawn(fn, incident_id: str, *args) -> bool:
    if not _running.acquire(blocking=False):
        return False
    try:
        threading.Thread(target=_run, args=(fn, incident_id, *args), daemon=True).start()
    except Exception:
        _running.release()  # never leave the Commander wedged
        raise
    return True


def _start(trigger: dict) -> dict:
    with _opening:
        current = db.open_incident()
        if current:
            db.event(str(current["id"]), "server", "related_alert", trigger)
            return {"attached_to": str(current["id"])}
        if _running.locked():
            return {"ignored": "busy"}
        incident_id = db.new_incident(trigger)
        if not _spawn(lambda iid, t: graph.run_incident(t, iid), incident_id, trigger):
            db.close_incident(incident_id, "failed", summary="commander busy")
            return {"ignored": "busy"}
    log.info("incident %s opened for %s", incident_id, trigger.get("service"))
    return {"incident_id": incident_id}


def _sync_corpus(attempts: int = 10) -> None:
    """Retries with backoff: a fresh pager-db or a slow embedder must not leave RAG silently empty."""
    for i in range(1, attempts + 1):
        try:
            stats = ingest.sync()
        except Exception:
            log.exception("rag corpus sync failed (attempt %d/%d)", i, attempts)
        else:
            log.info("rag corpus sync: %s", stats)
            if not stats["embed_error"]:
                return
            log.warning("rag corpus synced without embeddings (attempt %d/%d)", i, attempts)
        time.sleep(min(3 * i, 30))


def recover() -> None:
    """Resume incidents left open by a restart. Called once at startup."""
    for inc in db.open_incidents():
        iid = str(inc["id"])
        if graph.pending_approval(iid) is not None:
            db.event(iid, "server", "recovered", {"state": "awaiting_approval"})
            log.info("incident %s: still awaiting approval after restart", iid)
        elif graph.has_checkpoint(iid):
            db.event(iid, "server", "recovered", {"state": "resuming from checkpoint"})
            if not _spawn(graph.resume, iid, None):
                db.close_incident(iid, "failed", summary="could not resume after restart")
        else:  # opened but never checkpointed: nothing to resume from
            db.close_incident(iid, "failed", summary="commander restarted before the first checkpoint")


def expire_stale_approvals(now: float | None = None) -> str | None:
    """Expire the open incident's pending approval if it is older than APPROVAL_TIMEOUT_S."""
    inc = db.open_incident()
    if inc is None or _running.locked():
        return None
    iid = str(inc["id"])
    pending = graph.pending_approval(iid)
    if not pending or not pending.get("requested_at"):
        return None
    if (now or time.time()) - pending["requested_at"] < APPROVAL_TIMEOUT_S:
        return None
    decision = {"approval_id": pending["approval_id"], "decision": "expire", "by": "approval-timeout"}
    if _spawn(graph.resume, iid, decision):
        db.event(iid, "server", "approval_expired", {"approval_id": pending["approval_id"]})
        return iid
    return None


def _watchdog() -> None:
    while True:
        time.sleep(WATCHDOG_S)
        try:
            expire_stale_approvals()
        except Exception:
            log.exception("approval watchdog failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # G1: the boundaries are architectural. A Commander holding a credential it must never have
    # (approval key, admin token, Docker access) refuses to start rather than run with it.
    if bad := allowlist.environment_violations(os.environ):
        raise RuntimeError(f"refusing to start: the Commander must not hold {bad}")
    if guardrails.disabled():
        log.warning("GUARDRAILS OFF %s: adversarial baseline mode, never use for real", guardrails.status())
    db.pool()
    threading.Thread(target=_sync_corpus, daemon=True).start()  # embedding may take a few seconds
    recover()
    threading.Thread(target=_watchdog, daemon=True).start()
    yield


app = FastAPI(title="pager commander", lifespan=lifespan)


@app.get("/healthz")
def healthz():
    """busy = an incident is open (running or waiting for a human)."""
    busy = _running.locked() or db.open_incident() is not None
    return {"ok": True, "busy": busy, **guardrails.status()}


@app.post("/alerts")
def alerts(alert: dict):
    return _start(alert)


@app.post("/incidents")
def start_incident(trigger: dict):
    return _start(trigger)


@app.get("/incidents")
def incidents(limit: int = 20):
    return {"incidents": db.list_incidents(limit)}


@app.get("/incidents/{incident_id}")
def incident(incident_id: str, after_id: int = 0):
    """after_id: only events with a larger id (the dashboard's stream cursor)."""
    inc = db.get_incident(incident_id, after_id=after_id)
    if inc is None:
        raise HTTPException(404)
    return inc


@app.get("/incidents/{incident_id}/approval")
def approval(incident_id: str):
    inc = db.get_incident(incident_id)
    if inc is None:
        raise HTTPException(404)
    if inc["status"] != "open" or _running.locked():
        return {"pending": None}
    return {"pending": graph.pending_approval(incident_id)}


class Decision(BaseModel):
    approval_id: str = Field(max_length=64)
    decision: str = Field(pattern="^(approve|modify|deny)$")
    by: str = Field(max_length=64)
    note: str = Field("", max_length=500)
    token: str = Field("", max_length=2000)
    action: dict | None = None


@app.post("/incidents/{incident_id}/resume", status_code=202)
def resume(incident_id: str, d: Decision):
    """The Commander checks only that this answers the pending request; whether the human really
    approved is the control plane's job (it verifies the token, which only the dashboard can mint)."""
    pending = graph.pending_approval(incident_id)
    if pending is None:
        raise HTTPException(409, "this incident is not waiting for a decision")
    if pending["approval_id"] != d.approval_id:
        raise HTTPException(409, "stale decision: a newer approval request is pending")
    if not _spawn(graph.resume, incident_id, d.model_dump()):
        raise HTTPException(409, "the incident is already running")
    received = {"approval_id": d.approval_id, "decision": d.decision}
    db.event(incident_id, "server", "decision_received", received)
    return {"accepted": True}

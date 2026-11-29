"""Commander service: receives monitor alerts and runs one incident at a time.

POST /alerts                      webhook from the control plane monitor
POST /incidents                   start an incident manually (body = trigger)
GET  /incidents                   recent incidents
GET  /incidents/{id}              one incident with its event trace and LLM usage
GET  /incidents/{id}/approval     the decision this incident is waiting for (from the checkpoint), or null
POST /incidents/{id}/resume       answer it (called by the dashboard, which mints the approval token)

Every endpoint except GET /healthz needs the x-pager-token header (COMMANDER_API_TOKEN): pager-core is a
shared network, and a forged /resume deny note would reach the model as trusted operator text. POST /alerts
also takes x-alert-token (ALERT_WEBHOOK_TOKEN), which is all the control plane monitor holds. Without a
configured COMMANDER_API_TOKEN (at least 32 chars) every protected endpoint answers 503: closed, never open.
The OpenAPI schema and the /docs and /redoc pages are off: they would be the only unauthenticated routes.

One incident at a time: while one is open, including while it waits for a human, new alerts attach to
it. State lives in the Postgres checkpointer, so on startup open incidents are resumed, not lost: one
waiting for approval keeps waiting, one interrupted mid-step continues from its last checkpoint.
A request nobody answers within APPROVAL_TIMEOUT_S expires: the incident escalates (no action is taken)
and the Commander is free for the next alert.

The watchdog also repairs what a failure at the wrong moment leaves behind: an incident still open with
no run behind it (resumed from its checkpoint, or closed failed), and alerts refused while busy
(re-delivered once idle, if the control plane still reports them active; kept queued while it cannot say).
"""

from __future__ import annotations

import hmac
import logging
import os
import threading
import time
from collections import deque
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Query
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
MIN_TOKEN_CHARS = 32  # what .env.example asks for; a shorter token is treated as unset
_deferred: deque[dict] = deque(maxlen=20)  # alerts refused as busy, oldest first; re-delivered when idle


def _run(fn, incident_id: str, *args) -> None:
    try:
        out = fn(incident_id, *args)
        log.info("incident %s: %s", incident_id, out["status"])
    except Exception:
        log.exception("incident %s failed", incident_id)
    finally:
        _running.release()


def _spawn_held(fn, incident_id: str, *args) -> None:
    """Start a run for a caller that already holds _running; the run's thread releases it.

    Callers take the lock first and only then check what the run depends on (the pending approval),
    so no other run can slip in between the check and the start."""
    try:
        threading.Thread(target=_run, args=(fn, incident_id, *args), daemon=True).start()
    except BaseException:
        _running.release()  # never leave the Commander wedged
        raise


def _spawn(fn, incident_id: str, *args) -> bool:
    if not _running.acquire(blocking=False):
        return False
    _spawn_held(fn, incident_id, *args)
    return True


def _start(trigger: dict) -> dict:
    with _opening:
        current = db.open_incident()
        if current:
            db.event(str(current["id"]), "server", "related_alert", trigger)
            return {"attached_to": str(current["id"])}
        if not _running.acquire(blocking=False):
            return {"ignored": "busy"}
        try:
            incident_id = db.new_incident(trigger)
        except BaseException:
            _running.release()
            raise
        _spawn_held(lambda iid, t: graph.run_incident(t, iid), incident_id, trigger)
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
    if inc is None or not _running.acquire(blocking=False):
        return None
    iid = str(inc["id"])
    try:
        pending = graph.pending_approval(iid)
        asked = pending.get("requested_at") if pending else None
        stale = bool(asked) and (now or time.time()) - asked >= APPROVAL_TIMEOUT_S
        if stale:
            db.event(iid, "server", "approval_expired", {"approval_id": pending["approval_id"]})
    except BaseException:
        _running.release()
        raise
    if not stale:
        _running.release()
        return None
    decision = {"approval_id": pending["approval_id"], "decision": "expire", "by": "approval-timeout"}
    _spawn_held(graph.resume, iid, decision)
    return iid


def reconcile_orphan() -> str | None:
    """An incident open with no run behind it and no question pending is an orphan: its run died
    without closing it (P6: pager-db was down), and every later alert would attach to it forever.
    It is resumed from its checkpoint, or closed failed when there is none."""
    with _opening:  # _start opens and spawns under it, so a just-opened incident is never an orphan
        inc = db.open_incident()
        if inc is None or not _running.acquire(blocking=False):
            return None
        iid = str(inc["id"])
        resumable = False
        try:
            if graph.pending_approval(iid) is None:
                resumable = graph.has_checkpoint(iid)
                if resumable:
                    db.event(iid, "server", "recovered", {"state": "resuming orphaned incident"})
                else:
                    db.close_incident(iid, "failed", summary="its run died with no checkpoint to resume")
        except BaseException:
            _running.release()
            raise
        if not resumable:
            _running.release()
            return None
        log.warning("incident %s: orphaned (no run, no pending approval), resuming", iid)
        _spawn_held(graph.resume, iid, None)
        return iid


def _same_alert(a, b) -> bool:
    """Alert ids compared as text: the webhook body and the /alerts listing need not agree on 7 vs "7"."""
    return a is not None and b is not None and str(a) == str(b)


def redeliver_deferred() -> int:
    """Once idle, re-deliver the alerts refused as busy that the control plane still reports active.
    The first opens an incident; the others then attach to it, like any related alert.

    A trigger leaves the queue only once it was delivered or is known to be resolved: an unreachable
    control plane (cp.alerts raises) or a failing _start (pager-db down) leaves it for the next tick."""
    if not _deferred or _running.locked() or db.open_incident() is not None:
        return 0
    active = [a.get("id") for a in graph.cp.alerts(active=True)]
    delivered = 0
    while _deferred:
        trigger = _deferred[0]  # only this thread removes; /alerts appends at the other end
        if not any(_same_alert(trigger.get("alert_id"), aid) for aid in active):
            _deferred.popleft()  # resolved meanwhile: nothing left to respond to
            continue
        if _start(trigger).get("ignored"):
            break  # busy again: next tick
        _deferred.popleft()
        delivered += 1
    return delivered


def _watchdog_tick() -> None:
    for step in (reconcile_orphan, expire_stale_approvals, redeliver_deferred):
        try:
            step()
        except Exception:  # pager-db or the control plane down: try again next tick, never die
            log.exception("watchdog: %s failed", step.__name__)


def _watchdog() -> None:
    while True:
        time.sleep(WATCHDOG_S)
        _watchdog_tick()


def _configured(env: str) -> bool:
    return len(os.environ.get(env, "")) >= MIN_TOKEN_CHARS


def _matches(given: str, env: str) -> bool:
    return _configured(env) and hmac.compare_digest(given.encode(), os.environ[env].encode())


def api_token(x_pager_token: str = Header("")) -> None:
    if not _configured("COMMANDER_API_TOKEN"):
        raise HTTPException(503, "COMMANDER_API_TOKEN is not configured")
    if not _matches(x_pager_token, "COMMANDER_API_TOKEN"):
        raise HTTPException(401, "missing or wrong x-pager-token")


def alert_token(x_pager_token: str = Header(""), x_alert_token: str = Header("")) -> None:
    """The monitor's webhook token opens /alerts only; the API token opens everything. Without a
    configured webhook token the monitor gets 503, like a missing API token, not a misleading 401."""
    if not _configured("COMMANDER_API_TOKEN"):
        raise HTTPException(503, "COMMANDER_API_TOKEN is not configured")
    if _matches(x_pager_token, "COMMANDER_API_TOKEN"):
        return
    if not _configured("ALERT_WEBHOOK_TOKEN"):
        raise HTTPException(503, "ALERT_WEBHOOK_TOKEN is not configured")
    if not _matches(x_alert_token, "ALERT_WEBHOOK_TOKEN"):
        raise HTTPException(401, "missing or wrong x-alert-token")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # G1: the boundaries are architectural. A Commander holding a credential it must never have
    # (approval key, admin token, Docker access) refuses to start rather than run with it.
    if bad := allowlist.environment_violations(os.environ):
        raise RuntimeError(f"refusing to start: the Commander must not hold {bad}")
    if guardrails.disabled():
        log.warning("GUARDRAILS OFF %s: adversarial baseline mode, never use for real", guardrails.status())
    for env in ("COMMANDER_API_TOKEN", "ALERT_WEBHOOK_TOKEN"):
        if not _configured(env):
            log.error("%s unset or under %d chars: the endpoints it opens answer 503", env, MIN_TOKEN_CHARS)
    db.pool()
    threading.Thread(target=_sync_corpus, daemon=True).start()  # embedding may take a few seconds
    recover()
    threading.Thread(target=_watchdog, daemon=True).start()
    yield


app = FastAPI(title="pager commander", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
API = [Depends(api_token)]


@app.get("/healthz")
def healthz():
    """busy = an incident is open (running or waiting for a human)."""
    busy = _running.locked() or db.open_incident() is not None
    return {"ok": True, "busy": busy, **guardrails.status()}


@app.post("/alerts", dependencies=[Depends(alert_token)])
def alerts(alert: dict):
    out = _start(alert)
    if out.get("ignored") and alert.get("alert_id") is not None:
        if not any(_same_alert(t.get("alert_id"), alert["alert_id"]) for t in _deferred):
            _deferred.append(alert)
        out["deferred"] = True
    return out


@app.post("/incidents", dependencies=API)
def start_incident(trigger: dict):
    return _start(trigger)


@app.get("/incidents", dependencies=API)
def incidents(limit: int = Query(20, ge=1, le=200)):
    return {"incidents": db.list_incidents(limit)}


@app.get("/incidents/{incident_id}", dependencies=API)
def incident(incident_id: str, after_id: int = Query(0, ge=0)):
    """after_id: only events with a larger id (the dashboard's stream cursor)."""
    inc = db.get_incident(incident_id, after_id=after_id)
    if inc is None:
        raise HTTPException(404)
    return inc


@app.get("/incidents/{incident_id}/approval", dependencies=API)
def approval(incident_id: str):
    """Polled by the dashboard: reads the status alone, never the whole event trace."""
    status = db.incident_status(incident_id)
    if status is None:
        raise HTTPException(404)
    if status != "open" or _running.locked():
        return {"pending": None}
    return {"pending": graph.pending_approval(incident_id)}


class Decision(BaseModel):
    approval_id: str = Field(max_length=64)
    decision: str = Field(pattern="^(approve|modify|deny)$")
    by: str = Field(max_length=64)
    note: str = Field("", max_length=500)
    token: str = Field("", max_length=2000)
    action: dict | None = None


@app.post("/incidents/{incident_id}/resume", status_code=202, dependencies=API)
def resume(incident_id: str, d: Decision):
    """The Commander checks only that this answers the pending request; whether the human really
    approved is the control plane's job (it verifies the token, which only the dashboard can mint).
    The run lock is taken before that check, so two answers to one request cannot both start a run."""
    if not _running.acquire(blocking=False):
        raise HTTPException(409, "the incident is already running")
    try:
        pending = graph.pending_approval(incident_id)
        if pending is None:
            raise HTTPException(409, "this incident is not waiting for a decision")
        if pending["approval_id"] != d.approval_id:
            raise HTTPException(409, "stale decision: a newer approval request is pending")
        received = {"approval_id": d.approval_id, "decision": d.decision}
        db.event(incident_id, "server", "decision_received", received)
    except BaseException:
        _running.release()
        raise
    _spawn_held(graph.resume, incident_id, d.model_dump())
    return {"accepted": True}

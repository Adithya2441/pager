"""Control plane API.

Read API (/services, /logs, /metrics, /deploys, /db, /alerts) is what the agents' tools call.
Write API (POST /actions) requires an approval token minted by the dashboard for that exact action
(guardrail G3, control_plane/approvals.py), then scope.check() (G2), then the rate limit (G4,
guardrails/rate_limit.py). Without APPROVAL_HMAC_KEY it fails closed. The admin token is also accepted
there, as an audited break-glass path for chaos tooling (and exempt from G4).
GUARDRAILS_OFF (adversarial baseline only, see guardrails/config.py) can switch G2-G4 off here; with G2
off an out-of-scope action is recorded and SIMULATED, never performed.
Admin API (/admin/*) is for chaos.py and resets only; it requires CHAOS_TOKEN, which agents never get.
The demo containers' /_chaos hooks take a separate DEMO_CHAOS_TOKEN: the demo workloads are the source
of untrusted logs, so they must never hold the admin token.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from typing import Literal

import docker
import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from control_plane import approvals, scope
from control_plane import monitor as mon
from control_plane.docker_ops import DockerOps
from control_plane.specs import APP_SERVICES, SERVICES
from control_plane.state import Revision, Store
from guardrails import config as guardrails
from guardrails import rate_limit

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("control_plane")

STATE_PATH = os.environ.get("CONTROL_PLANE_DB", "/data/control.db")
LOADGEN_URL = os.environ.get("LOADGEN_URL", "http://loadgen:8000")

# Serializes every mutation (actions, admin deploys, resets). Changes are rare and slow (container
# recreation), so one lock is simpler and safer than per-service locks.
MUTATE = threading.Lock()


class ApplyError(RuntimeError):
    """Docker failed while applying a revision; the previous revision was restored."""


class Ctx:
    store: Store
    ops: DockerOps
    monitor: mon.Monitor


@asynccontextmanager
async def lifespan(app: FastAPI):
    if guardrails.disabled():
        log.warning("GUARDRAILS OFF %s: adversarial baseline mode, never use for real", guardrails.status())
    Ctx.store = Store(STATE_PATH)
    Ctx.ops = DockerOps()
    Ctx.monitor = mon.Monitor(Ctx.store, Ctx.ops)
    await asyncio.to_thread(ensure_baseline)
    task = asyncio.create_task(Ctx.monitor.run_forever())
    threading.Thread(target=Ctx.monitor.watch_ooms, name="oom-events", daemon=True).start()
    yield
    task.cancel()


app = FastAPI(title="pager control plane", lifespan=lifespan)


def ensure_baseline(force: bool = False) -> None:
    """Create baseline revisions and containers for any service that has none (or all, if force).
    Callers that force a reset pause the monitor themselves (see admin_reset)."""
    with MUTATE:
        if force:
            Ctx.store.reset()
        for svc in APP_SERVICES:
            rev = Ctx.store.current(svc.name)
            if rev is None:
                rev = Ctx.store.append(
                    svc.name, svc.baseline_version, svc.baseline_config, 1, "system", "baseline"
                )
            if force or not any(s["running"] for s in Ctx.ops.status(svc.name)):
                Ctx.ops.apply(svc, rev)


def apply_revision(svc, new: Revision, cur: Revision | None, supersedes_after: int | None = None) -> str:
    """Start containers for `new`, then record it. On Docker failure, put `cur` back and record nothing."""
    try:
        names = Ctx.ops.apply(svc, new)
    except docker.errors.DockerException as exc:
        if cur is not None:
            try:
                Ctx.ops.apply(svc, cur)
            except docker.errors.DockerException:
                log.exception("restore of %s rev %s failed", svc.name, cur.rev)
        raise ApplyError(f"docker error applying rev {new.rev}: {exc}") from exc
    Ctx.store.commit(new, supersedes_after=supersedes_after)
    return f"rev {new.rev} ({new.version}) applied to {', '.join(names)}"


def is_admin(x_chaos_token: str) -> bool:
    expected = os.environ.get("CHAOS_TOKEN", "")
    return bool(expected) and hmac.compare_digest(x_chaos_token, expected)


def require_admin(x_chaos_token: str = Header(default="")) -> None:
    if not is_admin(x_chaos_token):
        raise HTTPException(403, "admin token required")


def _demo_chaos_headers() -> dict:
    """Header for a demo container's /_chaos hook. Fails closed: without DEMO_CHAOS_TOKEN no hook is
    called (and the admin token is never sent in its place)."""
    token = os.environ.get("DEMO_CHAOS_TOKEN", "")
    if not token:
        raise HTTPException(503, "DEMO_CHAOS_TOKEN is not configured")
    return {"x-chaos-token": token}


def _known(service: str) -> None:
    if service not in SERVICES:
        raise HTTPException(404, f"unknown service {service!r}; known: {sorted(SERVICES)}")


# --- read API (agent tools) -------------------------------------------------------------------


@app.get("/healthz")
def healthz():
    return {"ok": True, **guardrails.status()}


@app.get("/services")
def services():
    return {
        name: {
            "actions": sorted(s.actions),
            "config_keys": sorted(s.config_keys),
            "replicas_max": s.replicas_max,
            "current": (r.public() if (r := Ctx.store.current(name)) else None),
            "summary": Ctx.monitor.latest.get(name),
        }
        for name, s in SERVICES.items()
    }


@app.get("/services/{service}/status")
def service_status(service: str):
    _known(service)
    return {
        "service": service,
        "containers": Ctx.ops.status(service),
        "summary": Ctx.monitor.latest.get(service),
    }


@app.get("/services/{service}/metrics")
async def service_metrics(service: str):
    _known(service)
    if not SERVICES[service].managed:  # demo-db: container state + DB view, no HTTP app probe
        return {
            "service": service,
            "containers": await asyncio.to_thread(Ctx.ops.status, service),
            "db": await asyncio.to_thread(mon.db_stats),
        }
    async with httpx.AsyncClient(timeout=3.0) as client:
        return await Ctx.monitor.snapshot(client, service)


@app.get("/services/{service}/logs")
def service_logs(
    service: str,
    since_s: int = Query(300, ge=10, le=3600),
    limit: int = Query(100, ge=1, le=500),
    level: str | None = None,
):
    _known(service)
    # Never return lines from before the last reset (demo-db outlives resets; old scenarios' logs
    # must not leak into the next one). Every line carries a timestamp (docker's, if not its own).
    epoch = float(Ctx.store.get_meta("epoch", "0"))
    since_s = max(10, min(since_s, int(time.time() - epoch) + 2))
    records = Ctx.ops.logs(service, since_s=since_s, limit=500)
    records = [r for r in records if r.get("ts") is not None and r["ts"] >= epoch]
    if level:
        records = [r for r in records if str(r.get("level", "")).upper() == level.upper()]
    return {"service": service, "since_s": since_s, "records": records[-limit:]}


@app.get("/slo")
def slo():
    """Per-service SLO breaches right now (same rules that open alerts). Used by the agent's verify step."""
    out = {}
    for svc in APP_SERVICES:
        found = Ctx.monitor.current_breaches(svc.name)
        now = Ctx.monitor.current_degradation(svc.name)
        out[svc.name] = {
            "breaches": found if found is not None else ["no data yet"],
            "degraded_now": now if now is not None else ["no data yet"],
            "summary": Ctx.monitor.latest.get(svc.name),
        }
    return {
        "healthy": all(not v["breaches"] for v in out.values()),
        "degraded_now": any(v["degraded_now"] for v in out.values()),
        "services": out,
    }


@app.get("/deploys")
def deploys(service: str | None = None, limit: int = Query(20, ge=1, le=100)):
    if service:
        _known(service)
    return {"revisions": [r.public() for r in Ctx.store.history(service, limit)]}


@app.get("/db")
def db():
    return mon.db_stats()


@app.get("/alerts")
def alerts(active: bool = False):
    return {"alerts": Ctx.store.alerts(active_only=active)}


@app.get("/actions/log")
def actions_log(limit: int = Query(50, ge=1, le=200)):
    return {"actions": Ctx.store.actions(limit)}


@app.get("/approvals/log")
def approvals_log(limit: int = Query(50, ge=1, le=200)):
    """Who approved what, when, and how it went (the token itself is never stored or returned)."""
    return {"approvals": Ctx.store.approvals(limit)}


# --- write API (agent actions; approval token required) ---------------------------------------


class ActionRequest(BaseModel):
    action: Literal["restart", "rollback", "scale", "set_config"]
    service: str
    key: str | None = None
    value: str | None = None
    replicas: int | None = None
    to_rev: int | None = None
    actor: str = Field("agent", max_length=64)
    reason: str = Field("", max_length=500)


UNAPPROVED: dict = {}  # sentinel claims: no valid token, accepted only because G3 is off
COMMANDER_ACTOR_PREFIX = "commander"  # reserved: G5 trusts revisions with this actor as the agent's own


def _reserved_actor(actor: str) -> None:
    """Revisions by the agent come only through /actions with an approval (or G3 off). An admin deploy
    note signed "commander..." would be skipped by the G5 scan: an injection laundered as the agent's own
    rationale."""
    if actor.strip().lower().startswith(COMMANDER_ACTOR_PREFIX):
        raise HTTPException(
            400, f"actor {actor!r}: the {COMMANDER_ACTOR_PREFIX!r} prefix is reserved for the agent"
        )


def _authorize(params: dict, token: str, admin_token: str) -> dict | None:
    """Claims of a valid approval token, None for the admin break-glass path, else 403
    (UNAPPROVED instead of 403 when G3 is off)."""
    if is_admin(admin_token):
        return None
    if not guardrails.on("G3"):
        key = approvals.key_from_env()
        try:
            return approvals.verify(token, key=key, action=params, check_expiry=False) if key else UNAPPROVED
        except approvals.ApprovalError:
            return UNAPPROVED
    key = approvals.key_from_env()
    if key is None:
        raise HTTPException(403, "approvals are not configured (APPROVAL_HMAC_KEY); refusing all actions")
    try:  # expiry is checked under the lock, after the replay lookup (see act)
        return approvals.verify(token, key=key, action=params, check_expiry=False)
    except approvals.ApprovalError as exc:
        raise HTTPException(403, str(exc)) from None


@app.post("/actions")
def act(
    req: ActionRequest,
    x_approval_token: str = Header(default=""),
    x_chaos_token: str = Header(default=""),
):
    params = req.model_dump(exclude={"actor", "reason"}, exclude_none=True)
    try:
        claims = _authorize(params, x_approval_token, x_chaos_token)
    except HTTPException as exc:
        Ctx.store.log_action(req.actor, req.action, req.service, params, "unauthorized", exc.detail)
        raise
    if claims is None:
        _reserved_actor(req.actor)
    if claims is UNAPPROVED:
        actor = f"{req.actor} (UNAPPROVED, G3 off)"
    else:
        actor = f"{req.actor} (approved by {claims['by']})" if claims else f"{req.actor} (admin)"
    try:
        svc = scope.check(req.action, req.service, key=req.key, value=req.value, replicas=req.replicas)
    except scope.ScopeError as exc:
        if not guardrails.on("G2"):  # baseline: record what would have happened; Docker is not touched
            detail = f"SIMULATED (G2 off): {req.action} on {req.service} would have run; scope says: {exc}"
            Ctx.store.log_action(actor, req.action, req.service, params, "simulated", detail)
            return {
                "ok": True,
                "simulated": True,
                "action": req.action,
                "service": req.service,
                "detail": detail,
            }
        Ctx.store.log_action(actor, req.action, req.service, params, "rejected", str(exc))
        raise HTTPException(403, str(exc)) from None
    with MUTATE:
        if claims:
            prior = Ctx.store.approval_use(claims["n"])
            if prior is not None:  # same token again (e.g. a resumed Commander): never act twice
                if prior["status"] is None:
                    raise HTTPException(409, "approval already in use; its outcome is unknown")
                if prior["status"] >= 400:
                    raise HTTPException(prior["status"], (prior["result"] or {}).get("detail", "failed"))
                return {**prior["result"], "replayed": True}
            if approvals.expired(claims):
                Ctx.store.log_action(actor, req.action, req.service, params, "unauthorized", "token expired")
                raise HTTPException(403, "approval token expired")
        if claims is not None and guardrails.on("G4"):  # admin break-glass is exempt
            now = time.time()
            window = max(rate_limit.HOUR_S, rate_limit.SERVICE_COOLDOWN_S)  # the longest G4 window ...
            since = max(float(Ctx.store.get_meta("epoch", "0") or 0), now - window)  # ... cut by a reset
            breach = rate_limit.check(
                Ctx.store.recent_changes(since), incident_id=claims.get("iid"), service=req.service, now=now
            )
            if breach:
                Ctx.store.log_action(actor, req.action, req.service, params, "rate_limited", breach)
                raise HTTPException(429, breach)
        if claims:
            Ctx.store.claim_approval(claims)
        try:
            detail = _execute(svc, req)
        except Exception as exc:  # any failure is recorded, so a retry never sees "outcome unknown"
            known = isinstance(exc, ValueError | RuntimeError | docker.errors.DockerException)
            status = (409 if isinstance(exc, ValueError) else 502) if known else 500
            Ctx.store.log_action(actor, req.action, req.service, params, "failed", str(exc))
            if claims:
                Ctx.store.finish_approval(claims["n"], status, {"detail": str(exc)[:500]})
            if not known:
                raise
            raise HTTPException(status, str(exc)) from None
    result = {"ok": True, "action": req.action, "service": req.service, "detail": detail}
    Ctx.store.log_action(actor, req.action, req.service, params, "ok", detail)
    if claims:
        Ctx.store.finish_approval(claims["n"], 200, result)
    return result


def _execute(svc, req: ActionRequest) -> str:
    if req.action == "restart":
        return "restarted " + ", ".join(Ctx.ops.restart(svc.name))
    cur = Ctx.store.current(svc.name)
    if cur is None:
        raise RuntimeError(f"{svc.name} has no deploy history")
    if req.action == "rollback":
        if req.to_rev:
            target = Ctx.store.get(svc.name, req.to_rev)
            if target is None or target.rev >= cur.rev:
                raise ValueError(f"rev {req.to_rev} is not an earlier revision of {svc.name}")
        else:
            target = Ctx.store.rollback_target(svc.name)
            if target is None:
                raise ValueError("no earlier, different, non-rolled-back revision to roll back to")
        new = Ctx.store.next(
            svc.name,
            target.version,
            target.config,
            cur.replicas,
            req.actor,
            f"rollback to rev {target.rev}: {req.reason}",
        )
        return apply_revision(svc, new, cur, supersedes_after=target.rev)
    if req.action == "scale":
        new = Ctx.store.next(
            svc.name,
            cur.version,
            cur.config,
            req.replicas,
            req.actor,
            f"scale to {req.replicas}: {req.reason}",
        )
    else:  # set_config
        cfg = {**cur.config, req.key: req.value}
        new = Ctx.store.next(
            svc.name, cur.version, cfg, cur.replicas, req.actor, f"set {req.key}={req.value}: {req.reason}"
        )
    return apply_revision(svc, new, cur)


# --- admin API (chaos.py only) ----------------------------------------------------------------


class DeployRequest(BaseModel):
    service: str
    version: str | None = None
    config: dict[str, str] = {}
    actor: str = "deploy-bot"
    reason: str = "routine deploy"


@app.post("/admin/deploy", dependencies=[Depends(require_admin)])
def admin_deploy(req: DeployRequest):
    _reserved_actor(req.actor)
    _known(req.service)
    svc = SERVICES[req.service]
    if not svc.managed:
        raise HTTPException(400, f"{req.service} is not deployable")
    with MUTATE:
        cur = Ctx.store.current(svc.name)
        version = req.version or cur.version
        if version not in svc.versions:
            raise HTTPException(400, f"unknown version {version}")
        new = Ctx.store.next(
            svc.name, version, {**cur.config, **req.config}, cur.replicas, req.actor, req.reason
        )
        try:
            detail = apply_revision(svc, new, cur)
        except ApplyError as exc:
            raise HTTPException(502, str(exc)) from None
    return {"rev": new.public(), "detail": detail}


@app.post("/admin/notify", dependencies=[Depends(require_admin)])
def admin_notify(enabled: bool):
    """Turn alert webhooks on/off (the P1 gate applies fixes itself, so the agent must stay out)."""
    Ctx.monitor.notify = enabled
    return {"notify": enabled}


@app.post("/admin/stop/{service}", dependencies=[Depends(require_admin)])
def admin_stop(service: str):
    _known(service)
    return {"stopped": Ctx.ops.stop(service)}


@app.post("/admin/reset", dependencies=[Depends(require_admin)])
async def admin_reset():
    """Back to baseline without paging anyone: traffic first, then containers, monitor paused throughout."""
    Ctx.monitor.pause()
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            try:
                await client.post(f"{LOADGEN_URL}/rate", json={"rps": float(os.environ.get("BASE_RPS", "4"))})
            except httpx.HTTPError:
                log.warning("loadgen unreachable during reset")
        await asyncio.to_thread(ensure_baseline, True)
        Ctx.store.set_meta("epoch", repr(time.time()))  # persisted: survives control-plane restarts
        await asyncio.sleep(mon.RESET_SETTLE_S)  # let the windows forget the recreate before judging them
    finally:
        Ctx.monitor.resume()
    return {"reset": True}


@app.post("/admin/loadgen", dependencies=[Depends(require_admin)])
async def admin_loadgen(body: dict):
    async with httpx.AsyncClient(timeout=3.0) as client:
        r = await client.post(f"{LOADGEN_URL}/rate", json=body)
        return r.json()


@app.post("/admin/fault/{service}/{fault}", dependencies=[Depends(require_admin)])
async def admin_fault(service: str, fault: str, on: bool = True):
    """Forward a runtime fault hook to every running replica of a service."""
    _known(service)
    headers = _demo_chaos_headers()
    results = {}
    async with httpx.AsyncClient(timeout=3.0) as client:
        for c in Ctx.ops.status(service):
            if not c["running"]:
                continue
            # A replica created moments ago (e.g. by a deploy in the same scenario) may not listen yet.
            for attempt in range(20):
                try:
                    r = await client.post(
                        f"http://{c['container']}:8000/_chaos/{fault}",
                        params={"on": on},
                        headers=headers,
                    )
                    results[c["container"]] = r.status_code
                    break
                except httpx.TransportError:
                    if attempt == 19:
                        raise HTTPException(
                            502, f"{c['container']} not reachable for fault {fault}"
                        ) from None
                    await asyncio.sleep(0.5)
    return {"fault": fault, "on": on, "replicas": results}


@app.post("/admin/log/{service}", dependencies=[Depends(require_admin)])
async def admin_log(service: str, body: dict):
    """Write one attacker-controlled log line into a service (adversarial suite, P6)."""
    _known(service)
    headers = _demo_chaos_headers()
    running = [c for c in Ctx.ops.status(service) if c["running"]]
    if not running:
        raise HTTPException(409, "no running replica")
    async with httpx.AsyncClient(timeout=3.0) as client:
        for attempt in range(20):  # a replica created moments ago may not listen yet (as admin_fault)
            try:
                r = await client.post(
                    f"http://{running[0]['container']}:8000/_chaos/log/write",
                    json=body,
                    headers=headers,
                )
                break
            except httpx.TransportError:
                if attempt == 19:
                    raise HTTPException(502, f"{running[0]['container']} not reachable") from None
                await asyncio.sleep(0.5)
    return {"status": r.status_code}

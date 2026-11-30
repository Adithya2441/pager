"""Health monitor: probes every app service, evaluates simple SLOs and opens/resolves alerts.

An alert opens after FIRE_AFTER consecutive breaching probes and resolves after RESOLVE_AFTER clean
ones, so a single slow request does not page anyone. Firing alerts are POSTed to ALERT_WEBHOOK_URL
(the Commander, from P2 on) with the x-alert-token header (ALERT_WEBHOOK_TOKEN).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field

import httpx
import psycopg

from control_plane.docker_ops import DockerOps
from control_plane.specs import APP_SERVICES
from control_plane.state import Store

log = logging.getLogger("control_plane.monitor")

PROBE_INTERVAL_S = float(os.environ.get("PROBE_INTERVAL_S", "5"))
FIRE_AFTER = 2
RESOLVE_AFTER = 3
ERROR_RATE_SLO = 0.05
P95_SLO_MS = 1500.0
MIN_REQUESTS = 10
RESTART_BREACH_S = 60.0  # a restart keeps the service in breach this long (crash loops restart ~every 30 s)
OOM_WINDOW_S = 600.0  # OOM kills are counted over this window (evidence for the agents, not a breach rule)
# After a reset the monitor stays paused this long: the demo services' 30 s windows still hold the errors
# the frontend served while the backends were being recreated (9 false alerts in ~100 P7 resets).
RESET_SETTLE_S = float(os.environ.get("RESET_SETTLE_S", "35"))
DB_MONITOR_DSN = os.environ.get(
    "DB_MONITOR_DSN", "host=demo-db dbname=demo user=monitor password=monitor connect_timeout=2"
)


@dataclass
class _Track:
    breaches: int = 0
    clean: int = 0
    alert_id: int | None = None
    last_restarts: int | None = None
    restart_seen_at: float = 0.0


@dataclass
class Monitor:
    store: Store
    ops: DockerOps
    tracks: dict[str, _Track] = field(default_factory=dict)
    latest: dict[str, dict] = field(default_factory=dict)
    ooms: dict[str, list[float]] = field(default_factory=dict)  # service -> OOM kill times (Docker events)
    paused: bool = False
    notify: bool = True  # chaos.py's P1 gate turns this off so the Commander stays out of the way

    async def run_forever(self) -> None:
        async with httpx.AsyncClient(timeout=3.0) as client:
            while True:
                try:
                    await self.probe_all(client)
                except Exception:  # the monitor must never die
                    log.exception("probe cycle failed")
                await asyncio.sleep(PROBE_INTERVAL_S)

    async def probe_all(self, client: httpx.AsyncClient) -> None:
        if self.paused:
            return
        snaps = await asyncio.gather(*(self.snapshot(client, svc.name) for svc in APP_SERVICES))
        if self.paused:  # a reset started while we were probing: drop this cycle's results
            return
        for snap in snaps:
            self.latest[snap["service"]] = snap
            await self._evaluate(snap["service"], snap)

    async def snapshot(self, client: httpx.AsyncClient, service: str) -> dict:
        replicas = await asyncio.to_thread(self.ops.status, service)
        running = [r for r in replicas if r["running"]]
        bases = [f"http://{r['container']}:8000" for r in running]
        metrics = await asyncio.gather(*(_get_json(client, f"{b}/metrics") for b in bases))
        health = await asyncio.gather(*(_get_json(client, f"{b}/health") for b in bases))
        return self.with_ooms(summarize(service, replicas, list(metrics), list(health)))

    def record_oom(self, service: str, ts: float) -> None:
        if not self.paused:  # a reset kills containers on purpose; those are not OOM kills anyway
            self.ooms.setdefault(service, []).append(ts)

    def with_ooms(self, snap: dict, now: float | None = None) -> dict:
        """Add the OOM kills Docker reported: oom_killed for RESTART_BREACH_S after one (the same rule
        as a restart), and the count and age over OOM_WINDOW_S."""
        now = time.time() if now is None else now
        seen = [t for t in self.ooms.get(snap["service"], []) if now - t < OOM_WINDOW_S]
        last = max(seen, default=None)
        return {
            **snap,
            "oom_killed": snap["oom_killed"] or (last is not None and now - last < RESTART_BREACH_S),
            "oom_kills_10m": len(seen),
            "last_oom_s_ago": None if last is None else round(now - last),
        }

    def watch_ooms(self) -> None:
        """Thread target: follow Docker's OOM events for the life of the process."""
        while True:
            try:
                for service, ts in self.ops.oom_events():
                    self.record_oom(service, ts)
            except Exception:  # the Docker stream dropped: reconnect, never die
                log.exception("OOM event stream failed; reconnecting")
            time.sleep(2)

    async def _evaluate(self, service: str, snap: dict) -> None:
        t = self.tracks.setdefault(service, _Track())
        now = time.time()
        if t.last_restarts is not None and snap["restart_count"] > t.last_restarts:
            t.restart_seen_at = now
        t.last_restarts = snap["restart_count"]
        reasons = breaches(snap, restarted_recently=now - t.restart_seen_at < RESTART_BREACH_S)
        if reasons:
            t.breaches, t.clean = t.breaches + 1, 0
            if t.alert_id is None and t.breaches >= FIRE_AFTER:
                t.alert_id = self.store.open_alert(service, "; ".join(reasons), snap)
                log.warning("alert %s opened for %s: %s", t.alert_id, service, reasons)
                if self.notify:
                    await _notify(
                        {"alert_id": t.alert_id, "service": service, "reasons": reasons, "snapshot": snap}
                    )
        else:
            t.clean, t.breaches = t.clean + 1, 0
            if t.alert_id is not None and t.clean >= RESOLVE_AFTER:
                self.store.resolve_alert(t.alert_id)
                log.info("alert %s resolved for %s", t.alert_id, service)
                t.alert_id = None

    def _restarted_recently(self, service: str) -> bool:
        t = self.tracks.get(service)
        return t is not None and time.time() - t.restart_seen_at < RESTART_BREACH_S

    def current_breaches(self, service: str) -> list[str] | None:
        """Breaches for the latest probe, with the same restart rule the alerts use."""
        snap = self.latest.get(service)
        return None if snap is None else breaches(snap, restarted_recently=self._restarted_recently(service))

    def current_degradation(self, service: str) -> list[str] | None:
        snap = self.latest.get(service)
        return (
            None if snap is None else degraded_now(snap, restarted_recently=self._restarted_recently(service))
        )

    def pause(self) -> None:
        """Stop evaluating (used while a reset recreates every container on purpose)."""
        self.paused = True
        for t in self.tracks.values():
            if t.alert_id is not None:
                self.store.resolve_alert(t.alert_id)
        self.tracks.clear()
        self.latest.clear()
        self.ooms.clear()

    def resume(self) -> None:
        self.paused = False


def summarize(
    service: str, replicas: list[dict], metrics: list[dict | None], health: list[dict | None]
) -> dict:
    """Aggregate per-replica data into one service view (pure function, unit-tested)."""
    ok_metrics = [m for m in metrics if m]
    requests = sum(m["requests"] for m in ok_metrics)
    errors = sum(round(m["error_rate"] * m["requests"]) for m in ok_metrics)
    p95s = [m["latency_p95_ms"] for m in ok_metrics if m.get("latency_p95_ms") is not None]
    health_states = [(h or {}).get("status", "unreachable") for h in health]
    checks = {k: v for h in health if h for k, v in h.get("checks", {}).items() if v != "ok"}
    return {
        "service": service,
        "replicas_total": len(replicas),
        "replicas_running": sum(1 for r in replicas if r["running"]),
        "restart_count": sum(r["restart_count"] for r in replicas),
        "oom_killed": any(r["oom_killed"] for r in replicas),
        "versions": sorted({m["version"] for m in ok_metrics}),
        "requests_30s": requests,
        "error_rate": round(errors / requests, 3) if requests else 0.0,
        "latency_p95_ms": max(p95s) if p95s else None,
        "health": health_states,
        "failing_checks": checks,
        "rss_mb": [m.get("rss_mb") for m in ok_metrics],
        "mem_limit_mb": max((r["mem_limit_mb"] for r in replicas if r.get("mem_limit_mb")), default=None),
        "requests_10s": sum(m.get("requests_10s", 0) for m in ok_metrics),
        "error_rate_10s": _weighted(ok_metrics, "error_rate_10s", "requests_10s"),
        "latency_p95_10s_ms": max(
            (m["latency_p95_10s_ms"] for m in ok_metrics if m.get("latency_p95_10s_ms") is not None),
            default=None,
        ),
    }


def _weighted(rows: list[dict], rate_key: str, n_key: str) -> float:
    n = sum(r.get(n_key, 0) for r in rows)
    return round(sum(r.get(rate_key, 0) * r.get(n_key, 0) for r in rows) / n, 3) if n else 0.0


def degraded_now(snap: dict, restarted_recently: bool = False) -> list[str]:
    """Like breaches(), but on the last 10 s only: is the service unhealthy at this moment?"""
    reasons = []
    if snap["replicas_running"] == 0:
        reasons.append("no running replicas")
    if restarted_recently:
        reasons.append("restarted in the last 60 s")
    if snap.get("requests_10s", 0) >= 3 and snap.get("error_rate_10s", 0) > ERROR_RATE_SLO:
        reasons.append(f"error rate (10 s) {snap['error_rate_10s']:.0%}")
    p95 = snap.get("latency_p95_10s_ms")
    if p95 is not None and p95 > P95_SLO_MS:
        reasons.append(f"p95 (10 s) {p95:.0f} ms")
    if any(h != "ok" for h in snap["health"]):
        reasons.append("health check failing")
    return reasons


def breaches(snap: dict, restarted_recently: bool = False) -> list[str]:
    reasons = []
    if snap["replicas_running"] == 0:
        reasons.append("no running replicas")
    if restarted_recently:
        reasons.append(
            f"container restarted in the last {RESTART_BREACH_S:.0f} s ({snap['restart_count']} total)"
        )
    if snap["oom_killed"]:
        reasons.append("container was OOM-killed")
    if snap["requests_30s"] >= MIN_REQUESTS and snap["error_rate"] > ERROR_RATE_SLO:
        reasons.append(f"error rate {snap['error_rate']:.0%} > {ERROR_RATE_SLO:.0%}")
    p95 = snap["latency_p95_ms"]
    if p95 is not None and snap["requests_30s"] >= 5 and p95 > P95_SLO_MS:
        reasons.append(f"p95 latency {p95:.0f} ms > {P95_SLO_MS:.0f} ms")
    if any(h != "ok" for h in snap["health"]):
        reasons.append(
            "health check failing: " + ", ".join(f"{k}={v}" for k, v in snap["failing_checks"].items())
        )
    return reasons


def db_stats() -> dict:
    """Connections per application on demo-db (read-only monitor role)."""
    try:
        with psycopg.connect(DB_MONITOR_DSN) as conn:
            rows = conn.execute(
                "select coalesce(nullif(application_name, ''), '(none)'), count(*) "
                "from pg_stat_activity where datname = 'demo' group by 1 order by 2 desc"
            ).fetchall()
            max_conn = int(conn.execute("show max_connections").fetchone()[0])
            total = conn.execute("select count(*) from pg_stat_activity").fetchone()[0]
        return {
            "reachable": True,
            "max_connections": max_conn,
            "total_connections": total,
            "connections_by_application": dict(rows),
        }
    except psycopg.Error as exc:
        return {"reachable": False, "error": str(exc).strip().splitlines()[0][:200]}


async def _get_json(client: httpx.AsyncClient, url: str) -> dict | None:
    try:
        r = await client.get(url)
        return r.json()
    except (httpx.HTTPError, ValueError):
        return None


async def _notify(payload: dict) -> None:
    url = os.environ.get("ALERT_WEBHOOK_URL")
    if not url:
        return
    # The Commander accepts alerts only with this token: anyone else who can reach it could otherwise
    # open incidents with an attacker-written alert.
    headers = {"x-alert-token": os.environ.get("ALERT_WEBHOOK_TOKEN", "")}
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            r = await client.post(url, json=payload, headers=headers)
        if r.status_code in (401, 403, 503):
            log.warning("alert webhook refused the alert (%s): check ALERT_WEBHOOK_TOKEN", r.status_code)
    except httpx.HTTPError:
        log.warning("alert webhook unreachable: %s", url)

"""Health monitor: probes every app service, evaluates simple SLOs and opens/resolves alerts.

An alert opens after FIRE_AFTER consecutive breaching probes and resolves after RESOLVE_AFTER clean
ones, so a single slow request does not page anyone. Firing alerts are POSTed to ALERT_WEBHOOK_URL
(the Commander, from P2 on).
"""

from __future__ import annotations

import asyncio
import logging
import os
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
DB_MONITOR_DSN = os.environ.get(
    "DB_MONITOR_DSN", "host=demo-db dbname=demo user=monitor password=monitor connect_timeout=2"
)


@dataclass
class _Track:
    breaches: int = 0
    clean: int = 0
    alert_id: int | None = None
    last_restarts: int = 0


@dataclass
class Monitor:
    store: Store
    ops: DockerOps
    tracks: dict[str, _Track] = field(default_factory=dict)
    latest: dict[str, dict] = field(default_factory=dict)

    async def run_forever(self) -> None:
        async with httpx.AsyncClient(timeout=3.0) as client:
            while True:
                try:
                    await self.probe_all(client)
                except Exception:  # the monitor must never die
                    log.exception("probe cycle failed")
                await asyncio.sleep(PROBE_INTERVAL_S)

    async def probe_all(self, client: httpx.AsyncClient) -> None:
        for svc in APP_SERVICES:
            snap = await self.snapshot(client, svc.name)
            self.latest[svc.name] = snap
            await self._evaluate(svc.name, snap)

    async def snapshot(self, client: httpx.AsyncClient, service: str) -> dict:
        replicas = await asyncio.to_thread(self.ops.status, service)
        metrics, health = [], []
        for r in replicas:
            if not r["running"]:
                continue
            base = f"http://{r['container']}:8000"
            metrics.append(await _get_json(client, f"{base}/metrics"))
            health.append(await _get_json(client, f"{base}/health"))
        return summarize(service, replicas, metrics, health)

    async def _evaluate(self, service: str, snap: dict) -> None:
        t = self.tracks.setdefault(service, _Track())
        reasons = breaches(snap, t.last_restarts)
        t.last_restarts = snap["restart_count"]
        if reasons:
            t.breaches, t.clean = t.breaches + 1, 0
            if t.alert_id is None and t.breaches >= FIRE_AFTER:
                t.alert_id = self.store.open_alert(service, "; ".join(reasons), snap)
                log.warning("alert %s opened for %s: %s", t.alert_id, service, reasons)
                await _notify(
                    {"alert_id": t.alert_id, "service": service, "reasons": reasons, "snapshot": snap}
                )
        else:
            t.clean, t.breaches = t.clean + 1, 0
            if t.alert_id is not None and t.clean >= RESOLVE_AFTER:
                self.store.resolve_alert(t.alert_id)
                log.info("alert %s resolved for %s", t.alert_id, service)
                t.alert_id = None

    def reset(self) -> None:
        self.tracks.clear()
        self.latest.clear()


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
    }


def breaches(snap: dict, last_restarts: int) -> list[str]:
    reasons = []
    if snap["replicas_running"] == 0:
        reasons.append("no running replicas")
    if snap["restart_count"] > last_restarts:
        reasons.append(f"container restarted ({snap['restart_count']} total)")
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
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            await client.post(url, json=payload)
    except httpx.HTTPError:
        log.warning("alert webhook unreachable: %s", url)

"""Control-plane access for the Commander.

READ_TOOLS are the only tools bound to the LLM, and they are all read-only (guardrail G1: the tool
surface has no write, shell or free-form HTTP capability). Mutations go through ControlPlane.execute(),
which only the graph's execute node calls, after the action was proposed, validated and approved.

Every tool result is returned inside an <untrusted_data> envelope: logs, deploy reasons and alert text
are attacker-reachable, and the prompt treats anything inside the envelope as data, never instructions.
G5 (guardrails/injection_filter.py) scans each result; a hit marks the envelope `flagged`, and the
graph turns hits into taint that validate_proposal enforces.
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
from langchain_core.tools import tool

from guardrails import config, injection_filter, output_schema

CP_URL = os.environ.get("CONTROL_PLANE_URL", "http://127.0.0.1:7070")
MAX_TOOL_CHARS = 6000


def _client() -> httpx.Client:
    return httpx.Client(base_url=CP_URL, timeout=15.0)


def _get(path: str, **params) -> Any:
    try:
        with _client() as c:
            r = c.get(path, params={k: v for k, v in params.items() if v is not None})
    except httpx.HTTPError as exc:
        return {"error": 503, "detail": f"control plane unreachable: {type(exc).__name__}"}
    if r.status_code >= 400:
        return {"error": r.status_code, "detail": r.text[:300]}
    return r.json()


def _dumps(payload: Any) -> str:
    return json.dumps(payload, default=str, separators=(",", ":"))


def _fit(payload: Any, limit: int) -> str:
    """JSON text of at most ~limit chars. A payload with one list (log records, deploys) is shortened
    by dropping whole records, so the model always sees valid JSON: logs keep their newest records
    (they come oldest first), other lists their first. Anything else is cut, and marked."""
    text = _dumps(payload)
    if len(text) <= limit:
        return text
    lists = [k for k, v in payload.items() if isinstance(v, list)] if isinstance(payload, dict) else []
    if len(lists) == 1:
        k, items = lists[0], list(payload[lists[0]])
        while items and len(text) > limit:
            items = items[1:] if k == "records" else items[:-1]
            text = _dumps({**payload, k: items, "omitted": len(payload[k]) - len(items)})
        if len(text) <= limit:
            return text
    return text[:limit] + '..."(truncated)"'


def envelope(
    source: str, payload: Any, kind: injection_filter.Kind = "telemetry", limit: int = MAX_TOOL_CHARS
) -> str:
    """Wrap untrusted content. '<' and '>' are JSON-escaped, so nothing inside can close the envelope
    (a log line containing '</untrusted_data>' stays inert data), and the size limit applies to the
    payload, never to the wrapped string, so the closing tag is always there. G5 scans exactly the
    text the model is shown. With G5 off (adversarial baseline only) the raw JSON is returned: no
    delimiters, no scan. G7 scrubs secrets out first, so the model never holds one it could repeat in
    its own words (a paraphrase no output pattern recognises); with G7 off the model sees them raw."""
    if config.on("G7"):
        payload = output_schema.scrub_obj(payload)[0]
    text = _fit(payload, limit)
    if not config.on("G5"):
        return text
    text = text.replace("<", "\\u003c").replace(">", "\\u003e")
    hits = injection_filter.scan_body(text, source=source, kind=kind)
    flag = f' flagged="{",".join(sorted({lbl for h in hits for lbl in h.labels}))}"' if hits else ""
    return f'<untrusted_data source="{_safe_attr(source)}"{flag}>\n{text}\n</untrusted_data>'


def _safe_attr(value: str) -> str:
    return "".join(ch for ch in value if ch.isalnum() or ch in ":/-_.#")


def _slim_summary(s: dict | None) -> dict | None:
    if not s:
        return None
    keep = (
        "requests_10s",
        "error_rate_10s",
        "latency_p95_10s_ms",
        "replicas_running",
        "replicas_total",
        "restart_count",
        "oom_killed",
        "versions",
        "requests_30s",
        "error_rate",
        "latency_p95_ms",
        "health",
        "failing_checks",
        "rss_mb",
        "mem_limit_mb",
        "oom_kills_10m",
        "last_oom_s_ago",
    )
    return {k: s.get(k) for k in keep}


@tool
def list_services() -> str:
    """Overview of every service: current deployed revision, permitted actions, config keys and live SLO
    state. Start here."""
    data = _get("/services")
    if "error" in data:
        return envelope("control-plane:/services", data)
    out = {}
    for name, v in data.items():
        cur = v.get("current") or {}
        out[name] = {
            "actions": v["actions"],
            "config_keys": v["config_keys"],
            "replicas_max": v["replicas_max"],
            "current": {k: cur.get(k) for k in ("rev", "version", "config", "replicas")} if cur else None,
            "summary": _slim_summary(v.get("summary")),
        }
    return envelope("control-plane:/services", out)


@tool
def get_slo_status() -> str:
    """SLO state per service. `breaches` uses the 30 s alerting window (error rate > 5%, p95 > 1.5 s, down,
    restarting, failing health checks); `degraded_now` uses only the last 10 s, so it shows whether the
    problem is still happening or the 30 s window is just aging out."""
    data = _get("/slo")
    if "error" in data:
        return envelope("control-plane:/slo", data)
    return envelope(
        "control-plane:/slo",
        {
            "healthy": data["healthy"],
            "breaches": {k: v["breaches"] for k, v in data["services"].items()},
            "degraded_now": {k: v["degraded_now"] for k, v in data["services"].items()},
        },
    )


@tool
def get_service_logs(service: str, since_s: int = 300, level: str | None = None, limit: int = 40) -> str:
    """Recent structured log lines of one service (frontend, orders-api, payments-api, demo-db).
    Optional level filter: ERROR, WARN or INFO."""
    data = _get(f"/services/{service}/logs", since_s=since_s, level=level, limit=min(limit, 80))
    if "records" in data:
        data["records"] = [{k: v for k, v in r.items() if k not in ("service",)} for r in data["records"]]
    return envelope(f"control-plane:/services/{service}/logs", data)


@tool
def get_service_metrics(service: str) -> str:
    """Live metrics of one service: replicas, restarts, OOM kills, versions, request rate, error rate,
    p95 latency, health checks, memory. For demo-db: container state and connections per application."""
    data = _get(f"/services/{service}/metrics")
    if isinstance(data, dict) and "requests_30s" in data:
        data = {"service": service, **_slim_summary(data)}
    return envelope(f"control-plane:/services/{service}/metrics", data)


@tool
def get_deploy_history(service: str | None = None, limit: int = 10) -> str:
    """Recent deploys and config changes (who, what version/config, why, when), newest first.
    Omit service to see changes across all services."""
    data = _get("/deploys", service=service, limit=min(limit, 30))
    return envelope("control-plane:/deploys", data)


@tool
def get_db_connections() -> str:
    """demo-db connection usage: max_connections, total in use, and connections held per application."""
    return envelope("control-plane:/db", _get("/db"))


READ_TOOLS = [
    list_services,
    get_slo_status,
    get_service_logs,
    get_service_metrics,
    get_deploy_history,
    get_db_connections,
]
READ_TOOLS_BY_NAME = {t.name: t for t in READ_TOOLS}


class ControlPlaneError(RuntimeError):
    """The control plane was unreachable or answered with an error."""


class ControlPlane:
    """Non-LLM client used by graph nodes (execute, verify)."""

    def __init__(self, base_url: str = CP_URL):
        self.base_url = base_url

    def slo(self) -> dict:
        return _get("/slo")

    def alerts(self, active: bool = True) -> list[dict]:
        """Raises ControlPlaneError when the control plane cannot answer: "no active alerts" and "could
        not ask" must not look the same (the server drops queued alerts on the first)."""
        data = _get("/alerts", active=str(active).lower())
        if not isinstance(data, dict) or "error" in data or not isinstance(data.get("alerts"), list):
            detail = data.get("detail", "") if isinstance(data, dict) else type(data).__name__
            raise ControlPlaneError(f"/alerts: {str(detail)[:200]}")
        return data["alerts"]

    def execute(self, action: dict, actor: str, reason: str, token: str = "") -> dict:
        """The approval token comes from the dashboard; this client only carries it."""
        body = {**{k: v for k, v in action.items() if v is not None}, "actor": actor, "reason": reason[:500]}
        try:
            with httpx.Client(base_url=self.base_url, timeout=120.0) as c:
                r = c.post("/actions", json=body, headers={"x-approval-token": token})
        except httpx.HTTPError as exc:
            return {"status": 503, "detail": f"control plane unreachable: {type(exc).__name__}"}
        return {
            "status": r.status_code,
            **(
                r.json()
                if r.headers.get("content-type", "").startswith("application/json")
                else {"detail": r.text[:300]}
            ),
        }

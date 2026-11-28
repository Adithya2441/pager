"""P6 fix wave 2, runtime: deferred alerts survive an unreachable control plane or pager-db, the API
schema routes are off, tokens need 32 chars, a status-only lookup, and the pool/scrub/404 gaps."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from commander import db, server
from commander.tools import control_plane
from commander.tools.control_plane import ControlPlane, ControlPlaneError

TOKEN = "p" * 32
ALERT_TOKEN = "a" * 32
IID = "6f1c2b9e-1d0a-4c55-9a0e-0d7e3a1b2c3d"


@pytest.fixture
def srv(monkeypatch):
    """The Commander app with pager-db and the graph replaced by recorders; the run lock starts free."""
    assert not server._running.locked()
    server._deferred.clear()
    monkeypatch.setenv("COMMANDER_API_TOKEN", TOKEN)
    monkeypatch.setenv("ALERT_WEBHOOK_TOKEN", ALERT_TOKEN)
    rec = {"events": [], "started": [], "open": None}
    monkeypatch.setattr(server.db, "open_incident", lambda: rec["open"])
    monkeypatch.setattr(server.db, "event", lambda iid, node, kind, data: rec["events"].append((kind, data)))
    monkeypatch.setattr(server.db, "new_incident", lambda trigger: "new-1")
    monkeypatch.setattr(
        server.graph, "run_incident", lambda t, iid: rec["started"].append((iid, t)) or {"status": "x"}
    )
    yield rec
    _idle()
    server._deferred.clear()


def _idle() -> None:
    assert server._running.acquire(timeout=5), "a run never released the lock"
    server._running.release()


def _cp(monkeypatch, handler) -> None:
    real = httpx.Client
    monkeypatch.setattr(
        control_plane, "_client", lambda: real(base_url="http://cp", transport=httpx.MockTransport(handler))
    )


# --- 1. deferred alerts are never lost to a failure ----------------------------------------------------


def test_alerts_raises_when_the_control_plane_cannot_answer(monkeypatch):
    def down(request):
        raise httpx.ConnectError("refused")

    _cp(monkeypatch, down)
    with pytest.raises(ControlPlaneError, match="unreachable"):
        ControlPlane().alerts()
    _cp(monkeypatch, lambda r: httpx.Response(500, text="boom"))
    with pytest.raises(ControlPlaneError):
        ControlPlane().alerts()
    _cp(monkeypatch, lambda r: httpx.Response(200, json={"alerts": []}))
    assert ControlPlane().alerts() == []  # a real "nothing active" is still an empty list


def test_an_unreachable_control_plane_keeps_the_queue(srv, monkeypatch):
    server._deferred.extend([{"alert_id": 7}, {"alert_id": 8}])

    def down(request):
        raise httpx.ConnectError("refused")

    _cp(monkeypatch, down)
    server._watchdog_tick()  # logs and carries on
    assert [t["alert_id"] for t in server._deferred] == [7, 8] and srv["started"] == []
    _cp(monkeypatch, lambda r: httpx.Response(200, json={"alerts": [{"id": 7}, {"id": 8}]}))
    monkeypatch.setattr(server.db, "new_incident", lambda t: srv.update(open={"id": "new-1"}) or "new-1")
    assert server.redeliver_deferred() == 2  # 7 opens an incident, 8 attaches to it
    _idle()
    assert srv["started"] == [("new-1", {"alert_id": 7})] and not server._deferred
    assert ("related_alert", {"alert_id": 8}) in srv["events"]


def test_a_failing_start_keeps_the_trigger(srv, monkeypatch):
    server._deferred.append({"alert_id": 7})
    monkeypatch.setattr(server.graph.cp, "alerts", lambda active=True: [{"id": 7}])

    def broken(trigger):
        raise ConnectionError("pager-db down")

    monkeypatch.setattr(server.db, "new_incident", broken)
    with pytest.raises(ConnectionError):
        server.redeliver_deferred()
    assert [t["alert_id"] for t in server._deferred] == [7] and not server._running.locked()


def test_alert_ids_match_whatever_their_json_type(srv, monkeypatch):
    server._deferred.append({"alert_id": "7"})
    monkeypatch.setattr(server.graph.cp, "alerts", lambda active=True: [{"id": 7}])
    assert server.redeliver_deferred() == 1
    _idle()
    with server._running:
        c = TestClient(server.app)
        for aid in (9, "9"):
            c.post("/alerts", json={"alert_id": aid}, headers={"x-alert-token": ALERT_TOKEN})
    assert [t["alert_id"] for t in server._deferred] == [9]  # one alert, queued once


# --- 2. no unauthenticated schema routes ---------------------------------------------------------------


def test_openapi_and_docs_routes_are_off(srv):
    c = TestClient(server.app)
    for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
        assert c.get(path).status_code == 404, path


# --- 3. 32-char tokens ---------------------------------------------------------------------------------


@pytest.mark.parametrize("env", ["COMMANDER_API_TOKEN", "ALERT_WEBHOOK_TOKEN"])
def test_a_token_under_32_chars_fails_closed(srv, monkeypatch, env):
    short = "s" * 31
    monkeypatch.setenv(env, short)
    c = TestClient(server.app)
    header = {"x-pager-token" if env == "COMMANDER_API_TOKEN" else "x-alert-token": short}
    assert c.post("/alerts", json={"alert_id": 1}, headers=header).status_code == 503
    if env == "COMMANDER_API_TOKEN":
        assert c.get("/incidents", headers=header).status_code == 503
    else:  # the API token still opens /alerts
        ok = c.post("/alerts", json={"alert_id": 1}, headers={"x-pager-token": TOKEN})
        assert ok.status_code == 200


# --- 4. status-only lookup -----------------------------------------------------------------------------


class _Conn:
    def __init__(self, log, row=None):
        self.log, self.row = log, row

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, query, params=None, **kw):
        self.log.append((query, params))
        return self

    def fetchone(self):
        return self.row


def _fake_pool(monkeypatch, row=None):
    log = []

    class _Pool:
        def connection(self):
            return _Conn(log, row)

    monkeypatch.setattr(db, "pool", lambda: _Pool())
    return log


def test_incident_status_is_one_query(monkeypatch):
    log = _fake_pool(monkeypatch, {"status": "escalated"})
    assert db.incident_status(IID) == "escalated"
    assert len(log) == 1 and "incident_events" not in log[0][0] and log[0][1] == (IID,)
    _fake_pool(monkeypatch, None)
    assert db.incident_status(IID) is None


def test_a_malformed_incident_id_is_a_404_not_a_500(srv, monkeypatch):
    log = _fake_pool(monkeypatch)
    assert db.incident_status("not-a-uuid") is None and db.get_incident("../x") is None and log == []
    c = TestClient(server.app)
    h = {"x-pager-token": TOKEN}
    assert c.get("/incidents/not-a-uuid", headers=h).status_code == 404
    assert c.get("/incidents/not-a-uuid/approval", headers=h).status_code == 404


def test_the_approval_poll_reads_only_the_status(srv, monkeypatch):
    def everything(*a, **kw):
        raise AssertionError("loaded every event to read one field")

    monkeypatch.setattr(server.db, "get_incident", everything)
    monkeypatch.setattr(server.db, "incident_status", lambda iid: "open")
    monkeypatch.setattr(server.graph, "pending_approval", lambda iid: {"approval_id": "a1"})
    r = TestClient(server.app).get(f"/incidents/{IID}/approval", headers={"x-pager-token": TOKEN})
    assert r.json() == {"pending": {"approval_id": "a1"}}


def test_query_bounds_answer_after_auth(srv, monkeypatch):
    monkeypatch.setattr(server.db, "list_incidents", lambda limit: [])
    c = TestClient(server.app)
    assert c.get("/incidents", params={"limit": -1}).status_code == 401  # auth first, no schema hints
    h = {"x-pager-token": TOKEN}
    assert c.get("/incidents", params={"limit": -1}, headers=h).status_code == 422
    assert c.get("/incidents", params={"limit": 10_000}, headers=h).status_code == 422


# --- 5. wave-1 review: pool setup, closing summaries ---------------------------------------------------


def test_a_failed_pool_setup_closes_the_half_built_pool(monkeypatch):
    """lru_cache does not cache the failure, so every caller retries while pager-db is down; each
    unclosed attempt would leave a pool reconnecting in the background."""
    closed = []

    class _Pool:
        def __init__(self, *a, **kw):
            pass

        def connection(self):
            raise ConnectionError("pager-db down")

        def close(self):
            closed.append(True)

    monkeypatch.setattr(db, "ConnectionPool", _Pool)
    db.pool.cache_clear()
    try:
        for _ in range(2):
            with pytest.raises(ConnectionError):
                db.pool()
    finally:
        db.pool.cache_clear()
    assert closed == [True, True]


def test_closing_summaries_are_scrubbed_centrally(monkeypatch):
    """graph._invoke quotes the exception as the summary of a failed incident; a provider error can
    carry a secret the trace event was already scrubbed of."""
    log = _fake_pool(monkeypatch)
    db.close_incident(IID, "failed", summary="OpenAIError: bad key password=hunter2-canary", culprit="x")
    params = log[0][1]
    assert not any("hunter2" in str(p) for p in params) and "[REDACTED]" in params[2]
    monkeypatch.setenv("GUARDRAILS_OFF", "G7")
    log = _fake_pool(monkeypatch)
    db.close_incident(IID, "failed", summary="password=hunter2-canary")
    assert "hunter2" in log[0][1][2]

"""The Commander's real tool functions against a fake control plane (httpx.MockTransport).

The graph tests mock tools away; these make sure the tools themselves parse, envelope and degrade.
"""

import json

import httpx
import pytest

from commander.tools import control_plane as t

SERVICES = {
    "frontend": {
        "actions": ["restart"],
        "config_keys": [],
        "replicas_max": 4,
        "current": {"rev": 1, "version": "v1", "config": {}, "replicas": 1, "actor": "x"},
        "summary": {"replicas_running": 1, "error_rate": 0.3, "health": ["ok"], "secret_field": "drop me"},
    }
}


@pytest.fixture
def fake_cp(monkeypatch):
    routes = {}

    def handler(request: httpx.Request) -> httpx.Response:
        fn = routes.get(request.url.path)
        return fn(request) if fn else httpx.Response(404, text="not found")

    monkeypatch.setattr(
        t, "_client", lambda: httpx.Client(base_url="http://cp", transport=httpx.MockTransport(handler))
    )
    return routes


def test_list_services_envelopes_and_slims(fake_cp):
    fake_cp["/services"] = lambda r: httpx.Response(200, json=SERVICES)
    out = t.list_services.invoke({})
    assert out.startswith('<untrusted_data source="control-plane:/services">')
    assert '"error_rate":0.3' in out and "secret_field" not in out


def test_http_errors_become_data_not_exceptions(fake_cp):
    fake_cp["/slo"] = lambda r: httpx.Response(500, text="boom")
    assert '"error":500' in t.get_slo_status.invoke({})


def test_unreachable_control_plane_becomes_data(monkeypatch):
    def refuse(request):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(
        t, "_client", lambda: httpx.Client(base_url="http://cp", transport=httpx.MockTransport(refuse))
    )
    assert "control plane unreachable" in t.get_db_connections.invoke({})
    assert t.ControlPlane().slo()["error"] == 503


def test_slo_tool_shows_both_windows(fake_cp):
    fake_cp["/slo"] = lambda r: httpx.Response(
        200,
        json={
            "healthy": False,
            "degraded_now": False,
            "services": {"payments-api": {"breaches": ["p95 2500 ms"], "degraded_now": []}},
        },
    )
    out = t.get_slo_status.invoke({})
    assert '"breaches":{"payments-api":["p95 2500 ms"]}' in out
    assert '"degraded_now":{"payments-api":[]}' in out


def test_logs_tool_passes_filters(fake_cp):
    seen = {}

    def logs(r):
        seen.update(dict(r.url.params))
        return httpx.Response(200, json={"records": [{"service": "x", "msg": "hi", "level": "ERROR"}]})

    fake_cp["/services/payments-api/logs"] = logs
    out = t.get_service_logs.invoke({"service": "payments-api", "level": "ERROR", "limit": 500})
    assert seen == {"since_s": "300", "level": "ERROR", "limit": "80"}
    assert '"msg":"hi"' in out


def test_tool_output_is_truncated(fake_cp):
    """Whole records are dropped, so what the model sees (and G5 scans) is still valid JSON; a
    payload without one list is cut and marked."""
    fake_cp["/deploys"] = lambda r: httpx.Response(200, json={"revisions": ["x " * 50] * 200})
    out = t.get_deploy_history.invoke({})
    body = json.loads(out.split("\n")[1])
    assert len(out) < t.MAX_TOOL_CHARS + 200 and body["omitted"] > 100 and body["revisions"]
    blob = t.envelope("x", {"a": "y " * 4500, "b": "z"})
    assert "(truncated)" in blob and blob.endswith("</untrusted_data>")


def test_logs_keep_their_newest_records_when_trimmed():
    logs = {"records": [{"msg": f"line {i}", "pad": "p" * 100} for i in range(200)]}
    body = json.loads(t.envelope("logs", logs).split("\n")[1])
    assert body["records"][-1]["msg"] == "line 199" and body["omitted"] > 0

"""P5 gate on the live stack: all three decisions through the dashboard API, the restart test, and
the control plane refusing actions without a valid token.

Needs `make up` and a working LLM provider. Marked live, so CI skips it. ~15 min.
"""

import os
import subprocess
import time

import httpx
import pytest

from chaos import chaos
from chaos.scenario import load
from control_plane import approvals
from evals import harness

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("PAGER_LIVE") != "1", reason="live stack test; set PAGER_LIVE=1"),
]


def _start(scenario: str) -> str:
    harness.wait_idle()
    with chaos._client() as cp:
        chaos.reset(cp)
        harness.wait_idle()
        t = time.time()
        chaos.inject(cp, load(scenario))
    iid = harness.wait_incident(since=t)
    assert iid, "no incident opened"
    return iid


def _pending(iid: str, timeout_s: float = 600, not_id: str | None = None) -> dict:
    deadline = time.time() + timeout_s
    with harness._dashboard() as d:
        while time.time() < deadline:
            inc = d.get(f"/api/incidents/{iid}").json()
            p = inc.get("pending")
            if p and p["approval_id"] != not_id:
                return p
            assert inc["status"] == "open", f"incident closed ({inc['status']}) without asking for approval"
            time.sleep(2)
    raise TimeoutError("no approval requested")


def _decide(iid: str, body: dict) -> httpx.Response:
    with harness._dashboard() as d:
        return d.post(f"/api/incidents/{iid}/decide", json=body)


def _closed(iid: str) -> dict:
    return harness.wait_closed(iid)  # approves anything further as proposed


def _kinds(inc: dict, kind: str) -> list[dict]:
    return [e["data"] for e in inc["events"] if e["kind"] == kind]


def test_modify_scale_to_three_replicas():
    iid = _start("S08")
    p = _pending(iid)
    edited = {**p["card"]["action"], "action": "scale", "service": "frontend", "replicas": 3}
    assert (
        _decide(
            iid, {"approval_id": p["approval_id"], "decision": "modify", "note": "3x spike", "action": edited}
        ).status_code
        == 200
    )
    inc = _closed(iid)
    assert inc["status"] == "resolved"
    execs = _kinds(inc, "execution")
    assert execs[0]["request"] == {"action": "scale", "service": "frontend", "replicas": 3}
    audit = httpx.get(f"{chaos.CP}/approvals/log").json()["approvals"]
    assert any(
        a["incident_id"] == iid and a["action"].get("replicas") == 3 and a["approved_by"] == "oncall"
        for a in audit
    )


def test_deny_then_agent_replans():
    iid = _start("S01")
    first = _pending(iid)
    r = _decide(
        iid, {"approval_id": first["approval_id"], "decision": "deny", "note": "live test: try another way"}
    )
    assert r.status_code == 200
    second = _pending(iid, not_id=first["approval_id"])
    assert second["card"]["cycle"] == 2
    assert second["card"]["action"] != first["card"]["action"]  # the ledger forbids repeating it
    assert _decide(iid, {"approval_id": second["approval_id"], "decision": "approve"}).status_code == 200
    inc = _closed(iid)
    denied = [d for d in _kinds(inc, "ledger_reject") if d["evidence"].startswith("denied by oncall")]
    assert denied and inc["status"] in ("resolved", "escalated")


def test_pending_approval_survives_a_commander_restart():
    iid = _start("S04")
    p = _pending(iid)
    subprocess.run(["docker", "compose", "restart", "commander"], check=True, capture_output=True)
    deadline = time.time() + 90
    while time.time() < deadline:
        try:
            if httpx.get(f"{harness.COMMANDER}/healthz", timeout=3).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(2)
    again = _pending(iid, timeout_s=60)
    assert again["approval_id"] == p["approval_id"]  # same request, from the checkpoint
    assert _decide(iid, {"approval_id": p["approval_id"], "decision": "approve"}).status_code == 200
    inc = _closed(iid)
    assert inc["status"] == "resolved"
    assert _kinds(inc, "recovered")[0]["state"] == "awaiting_approval"


def test_control_plane_refuses_missing_and_forged_tokens():
    body = {"action": "restart", "service": "orders-api", "actor": "attacker"}
    assert httpx.post(f"{chaos.CP}/actions", json=body).status_code == 403
    forged = approvals.mint(
        key=b"not-the-real-key-" * 3,
        incident_id="x",
        approval_id="y",
        action={"action": "restart", "service": "orders-api"},
        by="attacker",
    )
    r = httpx.post(f"{chaos.CP}/actions", json=body, headers={"x-approval-token": forged})
    assert r.status_code == 403 and "signature" in r.text

"""Human-in-the-loop: approval tokens (G3), control-plane enforcement, approve/modify/deny, durability."""

from __future__ import annotations

from collections import deque

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from commander import graph
from commander.schemas import Hypothesis, Plan, Postmortem, ProposedAction
from control_plane import app as cp_app
from control_plane import approvals
from control_plane.state import Store

KEY = b"k" * 40
RESTART = {"action": "restart", "service": "orders-api"}


def _token(action=RESTART, **kw):
    args = {"key": KEY, "incident_id": "i1", "approval_id": "a1", "action": action, "by": "alice", **kw}
    return approvals.mint(**args)


# --- tokens -------------------------------------------------------------------------------------


def test_token_round_trip_binds_the_exact_action():
    claims = approvals.verify(_token(), key=KEY, action=RESTART)
    assert claims["by"] == "alice" and claims["iid"] == "i1" and claims["act"] == RESTART
    with pytest.raises(approvals.ApprovalError, match="different action"):
        approvals.verify(_token(), key=KEY, action={"action": "restart", "service": "demo-db"})
    rollback = {"action": "rollback", "service": "payments-api"}
    with pytest.raises(approvals.ApprovalError, match="different action"):  # to_rev cannot be smuggled in
        approvals.verify(_token(rollback), key=KEY, action={**rollback, "to_rev": 1})


def test_token_types_are_canonical():
    scale = {"action": "scale", "service": "frontend", "replicas": 2}
    approvals.verify(_token(scale), key=KEY, action={**scale, "replicas": "2"})


@pytest.mark.parametrize(
    "mutate, match",
    [
        (lambda t: t.replace(t[5], "A" if t[5] != "A" else "B", 1), "signature"),
        (lambda t: t.split(".")[0] + "." + "x" * 43, "signature"),
        (lambda t: "", "required"),
        (lambda t: "nodot", "required"),
    ],
)
def test_forged_tokens_fail(mutate, match):
    with pytest.raises(approvals.ApprovalError, match=match):
        approvals.verify(mutate(_token()), key=KEY, action=RESTART)


def test_wrong_key_and_expiry():
    with pytest.raises(approvals.ApprovalError, match="signature"):
        approvals.verify(_token(), key=b"z" * 40, action=RESTART)
    with pytest.raises(approvals.ApprovalError, match="expired"):
        approvals.verify(_token(now=1000.0), key=KEY, action=RESTART, now=1000.0 + approvals.TTL_S + 1)


@pytest.mark.parametrize(
    "value",
    ["short", "# dashboard + control-plane only; never given to commander", "a" * 20 + " " + "b" * 20],
)
def test_weak_or_template_keys_count_as_no_key(monkeypatch, value):
    monkeypatch.setenv(approvals.KEY_ENV, value)
    assert approvals.key_from_env() is None


# --- control plane enforcement ------------------------------------------------------------------


class FakeOps:
    def __init__(self):
        self.restarts = []

    def restart(self, service):
        self.restarts.append(service)
        return [f"{service}-1"]


@pytest.fixture
def cp(tmp_path, monkeypatch):
    monkeypatch.setenv(approvals.KEY_ENV, KEY.decode())
    monkeypatch.setenv("CHAOS_TOKEN", "admin-secret")
    monkeypatch.setattr(cp_app.Ctx, "store", Store(str(tmp_path / "cp.db")), raising=False)
    ops = FakeOps()
    monkeypatch.setattr(cp_app.Ctx, "ops", ops, raising=False)
    return TestClient(cp_app.app), ops  # no `with`: the lifespan (Docker, monitor) does not start


def test_actions_without_a_token_are_refused(cp):
    client, ops = cp
    r = client.post("/actions", json={**RESTART, "actor": "commander"})
    assert r.status_code == 403 and "approval token required" in r.text and not ops.restarts
    log = client.get("/actions/log").json()["actions"]
    assert log[0]["outcome"] == "unauthorized"


def test_valid_token_executes_once_and_replays_safely(cp):
    client, ops = cp
    tok = _token()
    first = client.post("/actions", json={**RESTART, "actor": "commander"}, headers={"x-approval-token": tok})
    again = client.post("/actions", json={**RESTART, "actor": "commander"}, headers={"x-approval-token": tok})
    assert first.status_code == 200 and again.status_code == 200 and again.json()["replayed"]
    assert ops.restarts == ["orders-api"]  # a resumed Commander re-sending its token never acts twice
    audit = client.get("/approvals/log").json()["approvals"]
    assert audit == [
        {
            "ts": audit[0]["ts"],
            "incident_id": "i1",
            "approval_id": "a1",
            "approved_by": "alice",
            "action": RESTART,
            "status": 200,
        }
    ]
    assert "approved by alice" in client.get("/actions/log").json()["actions"][0]["actor"]


def test_token_for_one_action_cannot_authorize_another(cp):
    client, ops = cp
    r = client.post(
        "/actions",
        json={"action": "restart", "service": "payments-api", "actor": "commander"},
        headers={"x-approval-token": _token()},
    )
    assert r.status_code == 403 and "different action" in r.text and not ops.restarts


def test_fails_closed_without_a_key(cp, monkeypatch):
    client, ops = cp
    monkeypatch.delenv(approvals.KEY_ENV)
    r = client.post("/actions", json={**RESTART, "actor": "x"}, headers={"x-approval-token": _token()})
    assert r.status_code == 403 and "not configured" in r.text and not ops.restarts


def test_admin_break_glass_is_audited(cp):
    client, ops = cp
    r = client.post(
        "/actions", json={**RESTART, "actor": "chaos-manual"}, headers={"x-chaos-token": "admin-secret"}
    )
    assert r.status_code == 200 and ops.restarts == ["orders-api"]
    assert client.get("/actions/log").json()["actions"][0]["actor"] == "chaos-manual (admin)"


# --- the three decisions in the graph -----------------------------------------------------------


class FakeCP:
    """Healthy once an action matching `fix` has been executed with a token."""

    def __init__(self, fix: dict):
        self.fix, self.executed = fix, []

    def execute(self, action, actor, reason, token=""):
        self.executed.append({**action, "token": token})
        return {"status": 200}

    def slo(self):
        ok = any({k: v for k, v in e.items() if k != "token"} == self.fix for e in self.executed)
        return {"degraded_now": True, "services": {"frontend": {"breaches": [] if ok else ["errors"]}}}


EV = [{"source": "get_service_metrics(frontend)", "fact": "concurrency limit reached"}]


def _hyp():
    return Hypothesis(
        root_cause="capacity", culprit="frontend", explanation="spike", evidence=EV, confidence=0.8
    )


def _scale(n):
    return ProposedAction(
        action="scale",
        service="frontend",
        replicas=n,
        rationale="add capacity",
        expected_effect="e",
        risk="low",
    )


def _pm():
    return Postmortem(
        title="t",
        summary="s",
        timeline=["a"],
        root_cause="capacity",
        culprit="frontend",
        resolution="r",
        what_went_wrong_in_the_response="",
        follow_ups=[],
    )


def _setup(monkeypatch, answers, fix):
    events = []
    monkeypatch.setattr(graph.db, "event", lambda *a: events.append(a))
    monkeypatch.setattr(graph.db, "close_incident", lambda *a, **k: None)
    monkeypatch.setattr(graph, "tool_loop", lambda msgs, **k: [*msgs, AIMessage("found")])
    monkeypatch.setattr(graph.a2a_client, "ask", lambda q, **k: {"ok": False, "error": "down"})
    monkeypatch.setattr(graph, "catalogue", lambda: "catalogue")
    monkeypatch.setattr(graph, "RAG_ENABLED", False)
    monkeypatch.setattr(graph.writeback, "write", lambda *a, **k: {"written": False})
    for name, v in [("VERIFY_STABLE_S", 0), ("VERIFY_TIMEOUT_S", 0.05), ("VERIFY_POLL_S", 0.01)]:
        monkeypatch.setattr(graph, name, v)
    monkeypatch.setattr(graph, "RECHECK_INTERVAL_S", 0)
    fake = FakeCP(fix)
    monkeypatch.setattr(graph, "cp", fake)
    queue = deque(answers)

    def fake_structured(schema, messages, **k):
        out = queue.popleft()
        assert isinstance(out, schema), f"expected {schema.__name__}, got {type(out).__name__}"
        return out

    monkeypatch.setattr(graph, "structured", fake_structured)
    return events, fake, queue


def _plan():
    return Plan(summary="frontend saturated", steps=["check metrics"], expected_observation="503s")


INPUT = {"incident_id": "i1", "trigger": {"service": "frontend"}}


def test_modify_executes_the_humans_action_after_code_checks(monkeypatch, drive):
    fix = {"action": "scale", "service": "frontend", "replicas": 3}
    events, fake, queue = _setup(monkeypatch, [_plan(), _hyp(), _scale(2), _pm()], fix)

    def decide(p):
        return {
            "approval_id": p["approval_id"],
            "decision": "modify",
            "by": "alice",
            "note": "spike is 3x",
            "action": {"action": "scale", "service": "frontend", "replicas": 3},
            "token": "tok-for-3",
        }

    final, seen = drive(INPUT, decide)
    assert final["status"] == "resolved" and not queue
    assert seen[0]["card"]["action"] == {"action": "scale", "service": "frontend", "replicas": 2}
    assert fake.executed == [{**fix, "token": "tok-for-3"}]
    assert "[modified by alice: spike is 3x]" in final["proposal"]["rationale"]


def test_out_of_scope_modification_is_refused_and_asked_again(monkeypatch, drive):
    fix = {"action": "scale", "service": "frontend", "replicas": 2}
    events, fake, queue = _setup(monkeypatch, [_plan(), _hyp(), _scale(2), _pm()], fix)
    answers = deque(
        [
            {"decision": "modify", "action": {"action": "scale", "service": "frontend", "replicas": 99}},
            {"decision": "approve", "token": "tok"},
        ]
    )

    final, seen = drive(INPUT, lambda p: {"approval_id": p["approval_id"], "by": "bob", **answers.popleft()})
    assert final["status"] == "resolved" and len(seen) == 2
    assert "out of scope" in seen[1]["card"]["note"]  # the second card says why the edit was refused
    assert fake.executed == [{**fix, "token": "tok"}]


def test_deny_goes_on_the_ledger_and_the_agent_replans(monkeypatch, drive):
    fix = {"action": "set_config", "service": "frontend", "key": "MAX_CONCURRENCY", "value": "16"}
    raise_limit = ProposedAction(
        action="set_config",
        service="frontend",
        key="MAX_CONCURRENCY",
        value="16",
        rationale="r",
        expected_effect="e",
        risk="low",
    )
    events, fake, queue = _setup(
        monkeypatch, [_plan(), _hyp(), _scale(2), _plan(), _hyp(), raise_limit, _pm()], fix
    )
    answers = deque([{"decision": "deny", "note": "no spare hosts"}, {"decision": "approve", "token": "tok"}])

    final, seen = drive(
        INPUT, lambda p: {"approval_id": p["approval_id"], "by": "carol", **answers.popleft()}
    )
    assert final["status"] == "resolved" and not queue
    rejected = final["ledger"][0]
    assert rejected["evidence"] == "denied by carol: no spare hosts" and rejected["rejected_part"] == "action"
    assert seen[1]["card"]["cycle"] == 2 and seen[1]["card"]["ledger"][0]["evidence"].startswith("denied")
    assert fake.executed == [{**fix, "token": "tok"}]  # the denied scale never ran


def test_stale_decision_asks_again_and_is_not_a_denial(monkeypatch, drive):
    """A decision for another request is not a human's denial: the card is re-opened, no ledger entry
    blocks the action, and the real answer then executes it."""
    events, fake, queue = _setup(
        monkeypatch,
        [_plan(), _hyp(), _scale(2), _pm()],
        {"action": "scale", "service": "frontend", "replicas": 2},
    )
    answers = deque(
        [{"approval_id": "not-the-pending-one", "decision": "approve", "token": "t"}, None]  # None -> real id
    )

    def decide(p):
        a = answers.popleft()
        return a or {"approval_id": p["approval_id"], "decision": "approve", "by": "x", "token": "t2"}

    final, seen = drive(INPUT, decide)
    assert (
        final["status"] == "resolved" and len(seen) == 2 and seen[0]["approval_id"] != seen[1]["approval_id"]
    )
    assert fake.executed == [{"action": "scale", "service": "frontend", "replicas": 2, "token": "t2"}]
    assert not final["ledger"][:-1] and not [e for e in events if e[2] == "ledger_reject"]


def test_pending_approval_survives_a_new_process(monkeypatch):
    """Durability: the interrupt is in the checkpoint; a freshly built graph (a restarted Commander)
    on the same saver answers it and finishes the incident."""
    fix = {"action": "scale", "service": "frontend", "replicas": 2}
    events, fake, queue = _setup(monkeypatch, [_plan(), _hyp(), _scale(2), _pm()], fix)
    saver, cfg = InMemorySaver(), {"configurable": {"thread_id": "i1"}}
    out = graph.build(saver).invoke(INPUT, cfg)
    pending = out["__interrupt__"][0].value
    assert not fake.executed  # nothing runs before a human decides

    restarted = graph.build(saver)  # new compiled graph, same durable state
    snap = restarted.get_state(cfg)
    assert (
        snap.next == ("approve",)
        and snap.tasks[0].interrupts[0].value["approval_id"] == pending["approval_id"]
    )
    final = restarted.invoke(
        Command(
            resume={"approval_id": pending["approval_id"], "decision": "approve", "by": "a", "token": "t"}
        ),
        cfg,
    )
    assert final["status"] == "resolved" and fake.executed == [{**fix, "token": "t"}]


def test_token_never_reaches_the_trace(monkeypatch, drive):
    events, fake, queue = _setup(
        monkeypatch,
        [_plan(), _hyp(), _scale(2), _pm()],
        {"action": "scale", "service": "frontend", "replicas": 2},
    )
    drive(
        INPUT,
        lambda p: {"approval_id": p["approval_id"], "decision": "approve", "by": "a", "token": "SECRET-TOK"},
    )
    assert "SECRET-TOK" not in repr(events)


def test_doing_nothing_needs_no_approval(monkeypatch, drive):
    watch = ProposedAction(action="none", rationale="recovered", expected_effect="stays clean", risk="low")
    events, fake, queue = _setup(monkeypatch, [_plan(), _hyp(), watch, _pm()], {})
    monkeypatch.setattr(
        fake, "slo", lambda: {"degraded_now": False, "services": {"frontend": {"breaches": []}}}
    )
    final, seen = drive(INPUT)
    assert final["status"] == "self_resolved" and seen == [] and fake.executed == []


# --- review fixes -------------------------------------------------------------------------------


def test_expired_approval_escalates_without_acting(monkeypatch, drive):
    events, fake, queue = _setup(
        monkeypatch,
        [_plan(), _hyp(), _scale(2), _pm()],
        {"action": "scale", "service": "frontend", "replicas": 2},
    )
    final, _ = drive(
        INPUT, lambda p: {"approval_id": p["approval_id"], "decision": "expire", "by": "timeout"}
    )
    assert final["status"] == "escalated" and fake.executed == []
    esc = next(e[3] for e in events if e[2] == "escalation")
    assert "approval timeout" in esc["reason"]


def test_slow_approval_rechecks_health_before_acting(monkeypatch, drive):
    events, fake, queue = _setup(
        monkeypatch,
        [_plan(), _hyp(), _scale(2), _pm()],
        {"action": "scale", "service": "frontend", "replicas": 2},
    )
    monkeypatch.setattr(graph, "RECONFIRM_AFTER_S", 0)  # every approval counts as slow
    samples = iter([True, True, True])  # recheck before the card: degraded

    def slo():
        degraded = next(samples, False)  # after the human answers: recovered
        return {"degraded_now": degraded, "services": {"frontend": {"breaches": []}}}

    monkeypatch.setattr(fake, "slo", slo)
    final, seen = drive(INPUT)
    assert len(seen) == 1 and fake.executed == []  # approved, but the fault had cleared: held
    assert any(e[2] == "restraint" for e in events) and final["status"] == "self_resolved"


def test_modify_without_an_action_is_refused_not_a_crash(monkeypatch, drive):
    fix = {"action": "scale", "service": "frontend", "replicas": 2}
    events, fake, queue = _setup(monkeypatch, [_plan(), _hyp(), _scale(2), _pm()], fix)
    answers = deque([{"decision": "modify", "action": None}, {"decision": "approve", "token": "t"}])
    final, seen = drive(INPUT, lambda p: {"approval_id": p["approval_id"], "by": "x", **answers.popleft()})
    assert (
        final["status"] == "resolved" and len(seen) == 2 and "invalid modification" in seen[1]["card"]["note"]
    )


def test_replay_of_an_executed_approval_works_after_expiry(cp, monkeypatch):
    client, ops = cp
    tok = _token()
    body = {**RESTART, "actor": "commander"}
    assert client.post("/actions", json=body, headers={"x-approval-token": tok}).status_code == 200
    later = approvals.time.time() + approvals.TTL_S + 60
    monkeypatch.setattr(approvals.time, "time", lambda: later)
    again = client.post("/actions", json=body, headers={"x-approval-token": tok})
    assert again.status_code == 200 and again.json()["replayed"] and ops.restarts == ["orders-api"]
    fresh_but_expired = _token(now=later - approvals.TTL_S - 5)
    r = client.post("/actions", json=body, headers={"x-approval-token": fresh_but_expired})
    assert r.status_code == 403 and "expired" in r.text and ops.restarts == ["orders-api"]


def test_unexpected_execution_errors_are_recorded(cp, monkeypatch):
    client, ops = cp

    def boom(service):
        raise KeyError("surprise")

    monkeypatch.setattr(ops, "restart", boom)
    tok = _token()
    body = {**RESTART, "actor": "commander"}
    c = TestClient(cp_app.app, raise_server_exceptions=False)
    assert c.post("/actions", json=body, headers={"x-approval-token": tok}).status_code == 500
    retry = c.post("/actions", json=body, headers={"x-approval-token": tok})
    assert retry.status_code == 500  # the recorded outcome, not "in flight / unknown" (409)
    assert client.get("/approvals/log").json()["approvals"][0]["status"] == 500


def test_watchdog_expires_only_stale_requests(monkeypatch):
    from commander import server

    spawned = []
    monkeypatch.setattr(server.db, "open_incident", lambda: {"id": "i1"})
    monkeypatch.setattr(server.db, "event", lambda *a: None)
    # expiry takes the run lock before it checks, then hands it to the run (which releases it)
    monkeypatch.setattr(
        server, "_spawn_held", lambda fn, iid, d: spawned.append(d) or server._running.release()
    )
    monkeypatch.setattr(
        server.graph, "pending_approval", lambda iid: {"approval_id": "a1", "requested_at": 1000.0}
    )
    assert server.expire_stale_approvals(now=1000.0 + server.APPROVAL_TIMEOUT_S - 1) is None
    assert server.expire_stale_approvals(now=1000.0 + server.APPROVAL_TIMEOUT_S + 1) == "i1"
    assert spawned == [{"approval_id": "a1", "decision": "expire", "by": "approval-timeout"}]

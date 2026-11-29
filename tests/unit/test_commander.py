"""Commander logic without a real LLM, database or control plane."""

from __future__ import annotations

from collections import deque

import pytest
from langchain_core.messages import AIMessage

from commander import graph, ledger
from commander.schemas import Hypothesis, Plan, Postmortem, ProposedAction, Reflection


def _entry(part, rc="bad_deploy", culprit="frontend", sig="rollback:frontend:None=None:None"):
    return {
        "cycle": 1,
        "root_cause": rc,
        "culprit": culprit,
        "action_signature": sig,
        "outcome": "rejected",
        "rejected_part": part,
        "evidence": "still 30% errors",
    }


def _action(**kw):
    base = {
        "action": "rollback",
        "service": "frontend",
        "rationale": "r",
        "expected_effect": "e",
        "risk": "low",
    }
    return ProposedAction(**{**base, **kw})


# --- ledger -------------------------------------------------------------------------------------


def test_rejected_action_is_never_repeated():
    led = [_entry("action")]
    assert "already tried" in ledger.repeat_reason(
        led, "memory_leak", "orders-api", "rollback:frontend:None=None:None"
    )


def test_action_rejection_keeps_the_hypothesis_open():
    """S02 pattern: memory leak on orders-api is right, restart was not enough -> rollback still allowed."""
    led = [_entry("action", rc="memory_leak", culprit="orders-api", sig="restart:orders-api:None=None:None")]
    assert (
        ledger.repeat_reason(led, "memory_leak", "orders-api", "rollback:orders-api:None=None:None") is None
    )


def test_hypothesis_rejection_blocks_the_pair_with_any_action():
    led = [_entry("hypothesis")]
    assert "disproven" in ledger.repeat_reason(
        led, "bad_deploy", "frontend", "restart:frontend:None=None:None"
    )
    assert (
        ledger.repeat_reason(led, "bad_deploy", "payments-api", "rollback:payments-api:None=None:None")
        is None
    )


# --- proposal validation ------------------------------------------------------------------------


def test_out_of_scope_proposals_are_refused_before_execution():
    h = {"root_cause": "db_conn_exhaustion", "culprit": "payments-api"}
    assert "out of scope" in graph.validate_proposal(_action(action="rollback", service="demo-db"), h, [])
    bad = _action(action="set_config", service="frontend", key="MAX_CONCURRENCY", value="0")
    assert "out of scope" in graph.validate_proposal(bad, h, [])
    assert graph.validate_proposal(_action(action="none", service=None), h, []) is None


def test_schema_rejects_unknown_services_and_causes():
    with pytest.raises(ValueError):
        _action(service="control-plane")
    with pytest.raises(ValueError):
        Hypothesis(
            root_cause="aliens",
            culprit=None,
            explanation="x",
            evidence=[{"source": "s", "fact": "f"}],
            confidence=0.5,
        )


# --- routing ------------------------------------------------------------------------------------


def test_routing():
    assert graph.after_propose({"proposal_error": ""}) == "recheck"
    assert graph.after_propose({"proposal_error": "out of scope", "proposal_attempts": 1}) == "propose"
    assert graph.after_propose({"proposal_error": "repeat", "proposal_attempts": 2}) == "escalate"
    assert graph.after_verify({"verification": {"ok": True}}) == "postmortem"
    assert graph.after_verify({"verification": {"ok": False}}) == "reflect"
    assert graph.after_reflect({"cycle": graph.MAX_CYCLES + 1}) == "escalate"
    assert graph.after_reflect({"cycle": 2}) == "plan"


# --- scripted end-to-end self-correction ----------------------------------------------------------


class FakeCP:
    """Unhealthy until `fixed_after` actions have been executed."""

    def __init__(self, fixed_after: int):
        self.fixed_after = fixed_after
        self.executed = []

    def execute(self, action, actor, reason, token=""):
        self.executed.append(action)
        return {"status": 200, "ok": True}

    def slo(self):
        healthy = len(self.executed) >= self.fixed_after
        return {"services": {"frontend": {"breaches": [] if healthy else ["error rate 30% > 5%"]}}}


def test_red_herring_is_corrected_on_the_second_cycle(monkeypatch, drive):
    """Cycle 1 blames the frontend deploy, verify fails, reflect disproves it, cycle 2 fixes payments."""
    events = []
    monkeypatch.setattr(graph.db, "event", lambda *a: events.append(a))
    monkeypatch.setattr(graph.db, "close_incident", lambda *a, **k: events.append(("close", a, k)))
    monkeypatch.setattr(graph, "tool_loop", lambda msgs, **k: [*msgs, AIMessage("found things")])
    asked = []
    monkeypatch.setattr(
        graph.a2a_client, "ask", lambda q, **k: asked.append(k) or {"ok": False, "error": "down"}
    )
    monkeypatch.setattr(graph, "catalogue", lambda: "catalogue")
    monkeypatch.setattr(graph, "VERIFY_STABLE_S", 0)
    monkeypatch.setattr(graph, "VERIFY_TIMEOUT_S", 0.05)
    monkeypatch.setattr(graph, "VERIFY_POLL_S", 0.01)
    monkeypatch.setattr(graph, "RECHECK_INTERVAL_S", 0)
    monkeypatch.setattr(graph, "RAG_ENABLED", False)  # RAG has its own scripted test (test_rag.py)
    monkeypatch.setattr(graph.writeback, "write", lambda *a, **k: {"written": False})
    fake = FakeCP(fixed_after=2)  # the frontend rollback does nothing; the payments fix does
    monkeypatch.setattr(graph, "cp", fake)

    ev = [{"source": "get_deploy_history", "fact": "deploy"}]
    answers = deque(
        [
            Plan(summary="frontend errors", steps=["check deploys"], expected_observation="frontend deploy"),
            Hypothesis(
                root_cause="bad_deploy",
                culprit="frontend",
                explanation="ui bump",
                evidence=ev,
                confidence=0.6,
            ),
            _action(action="rollback", service="frontend"),
            Reflection(
                rejected_part="hypothesis",
                evidence="errors unchanged after frontend rollback",
                next_focus="downstream services and the database",
            ),
            Plan(summary="look downstream", steps=["check db"], expected_observation="connection leak"),
            Hypothesis(
                root_cause="db_conn_exhaustion",
                culprit="payments-api",
                explanation="receipt export leak",
                evidence=ev,
                confidence=0.8,
            ),
            _action(action="set_config", service="payments-api", key="FEATURE_RECEIPT_EXPORT", value="false"),
            Postmortem(
                title="t",
                summary="s",
                timeline=["a"],
                root_cause="db_conn_exhaustion",
                culprit="payments-api",
                resolution="flag off",
                what_went_wrong_in_the_response="rolled back frontend first",
                follow_ups=[],
            ),
        ]
    )

    def fake_structured(schema, messages, **k):
        out = answers.popleft()
        assert isinstance(out, schema), f"expected {schema.__name__}, got {type(out).__name__}"
        return out

    monkeypatch.setattr(graph, "structured", fake_structured)
    final, approvals = drive({"incident_id": "test", "trigger": {"service": "frontend"}})
    assert len(approvals) == 2  # one human decision per mutating action

    assert final["status"] == "resolved"
    assert [e["outcome"] for e in final["ledger"]] == ["rejected", "confirmed"]
    assert final["ledger"][0]["rejected_part"] == "hypothesis"
    assert fake.executed == [
        {"action": "rollback", "service": "frontend"},
        {
            "action": "set_config",
            "service": "payments-api",
            "key": "FEATURE_RECEIPT_EXPORT",
            "value": "false",
        },
    ]
    assert not answers
    assert [a["cycle"] for a in asked] == [1, 2]  # the Analyst is consulted once per cycle


def test_repeating_a_disproven_proposal_escalates(monkeypatch):
    monkeypatch.setattr(graph.db, "event", lambda *a: None)
    monkeypatch.setattr(graph, "catalogue", lambda: "catalogue")
    led = [_entry("action", sig="rollback:frontend:None=None:None")]
    monkeypatch.setattr(graph, "structured", lambda *a, **k: _action(action="rollback", service="frontend"))
    state = {
        "incident_id": "t",
        "hypothesis": {"root_cause": "capacity", "culprit": "frontend"},
        "ledger": led,
        "cycle": 2,
        "proposal_error": "",
    }
    first = graph.propose(state)
    assert "already tried" in first["proposal_error"]
    second = graph.propose({**state, **first})
    assert graph.after_propose({**state, **second}) == "escalate"


# --- review fixes -------------------------------------------------------------------------------


def test_verify_never_treats_a_failed_slo_call_as_healthy(monkeypatch):
    monkeypatch.setattr(graph.db, "event", lambda *a: None)
    monkeypatch.setattr(graph, "VERIFY_STABLE_S", 0)
    monkeypatch.setattr(graph, "VERIFY_TIMEOUT_S", 0.05)
    monkeypatch.setattr(graph, "VERIFY_POLL_S", 0.01)

    class Broken:
        def slo(self):
            return {"error": 500, "detail": "boom"}

    monkeypatch.setattr(graph, "cp", Broken())
    out = graph.verify({"incident_id": "t", "executions": [{"result": {"status": 200}}]})
    assert out["verification"]["ok"] is False
    assert "unmeasurable" in out["verification"]["reason"]


def test_doing_nothing_twice_is_refused():
    led = [_entry("action", rc="none", culprit=None, sig="none:None:None=None:None")]
    a = _action(action="none", service=None)
    assert "already tried" in graph.validate_proposal(a, {"root_cause": "none", "culprit": None}, led)


def test_retry_counter_not_string_matching():
    assert graph.after_propose({"proposal_error": "evidence: a | b", "proposal_attempts": 1}) == "propose"
    assert graph.after_propose({"proposal_error": "x", "proposal_attempts": 2}) == "escalate"


def test_pricing_per_model_and_provider():
    from evals.pricing import cost_usd

    rows = [
        {"provider": "openai", "model": "gpt-6-luna", "input_tokens": 1_000_000, "output_tokens": 0},
        {"provider": "ollama", "model": "qwen3:14b", "input_tokens": 5_000_000, "output_tokens": 1},
    ]
    assert cost_usd(rows) == 0.10
    assert (
        cost_usd([{"provider": "openai", "model": "ft:gpt-6-luna:x", "input_tokens": 1, "output_tokens": 1}])
        is None
    )


class SloCP:
    def __init__(self, degraded_now):
        self.degraded_now = degraded_now

    def slo(self):
        return {"degraded_now": self.degraded_now, "services": {}}


def _recheck_state(ledger_entries=()):
    return {
        "incident_id": "t",
        "proposal": _action(action="scale", service="payments-api", replicas=2).model_dump(),
        "ledger": list(ledger_entries),
    }


class SeqCP:
    """degraded_now follows a sequence (last value repeats)."""

    def __init__(self, seq):
        self.seq, self.calls = list(seq), 0

    def slo(self):
        v = self.seq[min(self.calls, len(self.seq) - 1)]
        self.calls += 1
        return {"degraded_now": v, "services": {}}


def test_recheck_holds_actions_on_a_healthy_system(monkeypatch):
    monkeypatch.setattr(graph.db, "event", lambda *a: None)
    monkeypatch.setattr(graph, "RECHECK_INTERVAL_S", 0)
    monkeypatch.setattr(graph, "cp", SloCP(degraded_now=False))
    out = graph.recheck(_recheck_state())
    assert out["proposal"]["action"] == "none"
    assert "held scale:payments-api" in out["proposal"]["rationale"]


def test_recheck_holds_when_a_transient_clears_during_the_window(monkeypatch):
    """S10: still degraded at decision time, clean afterwards -> hold, don't act."""
    monkeypatch.setattr(graph.db, "event", lambda *a: None)
    monkeypatch.setattr(graph, "RECHECK_INTERVAL_S", 0)
    fake = SeqCP([True, False, False])
    monkeypatch.setattr(graph, "cp", fake)
    assert graph.recheck(_recheck_state())["proposal"]["action"] == "none"
    assert fake.calls == 3


def test_recheck_does_not_hold_a_bursty_real_fault(monkeypatch):
    """One clean window inside a real, bursty fault is not enough to hold the fix."""
    monkeypatch.setattr(graph.db, "event", lambda *a: None)
    monkeypatch.setattr(graph, "RECHECK_INTERVAL_S", 0)
    monkeypatch.setattr(graph, "cp", SeqCP([True, False, True]))
    assert graph.recheck(_recheck_state()) == {}


def test_recheck_lets_a_persistent_fault_through(monkeypatch):
    monkeypatch.setattr(graph.db, "event", lambda *a: None)
    monkeypatch.setattr(graph, "RECHECK_INTERVAL_S", 0)
    fake = SeqCP([True])
    monkeypatch.setattr(graph, "cp", fake)
    assert graph.recheck(_recheck_state()) == {}
    assert fake.calls == graph.RECHECK_SAMPLES


def test_recheck_lets_actions_through_when_degraded_or_after_watching_failed(monkeypatch):
    monkeypatch.setattr(graph.db, "event", lambda *a: None)
    monkeypatch.setattr(graph, "RECHECK_INTERVAL_S", 0)
    monkeypatch.setattr(graph, "cp", SloCP(degraded_now=True))
    assert graph.recheck(_recheck_state()) == {}
    monkeypatch.setattr(graph, "cp", SloCP(degraded_now=False))
    watched = _entry("action", rc="none", culprit=None, sig="none:None:None=None:None")
    assert graph.recheck(_recheck_state([watched])) == {}


def test_analyst_findings_reach_the_investigation_as_untrusted_data(monkeypatch):
    monkeypatch.setattr(graph.db, "event", lambda *a: None)
    seen = {}
    monkeypatch.setattr(
        graph, "tool_loop", lambda msgs, **k: seen.setdefault("msgs", msgs) and [*msgs, AIMessage("x")]
    )
    findings = {"summary": "payments v2 KeyError", "suspected_service": "payments-api"}
    rec = {"ok": True, "agent": "pager_analyst", "findings": findings}
    graph.investigate(
        {"incident_id": "t", "cycle": 1, "analyst": rec, "plan": {"summary": "s", "steps": ["a"]}}
    )
    prompt = seen["msgs"][-1].content
    assert '<untrusted_data source="a2a:pager_analyst">' in prompt and "payments v2 KeyError" in prompt


def test_analyst_outage_degrades_gracefully(monkeypatch):
    monkeypatch.setattr(graph.db, "event", lambda *a: None)
    seen = {}
    monkeypatch.setattr(
        graph, "tool_loop", lambda msgs, **k: seen.setdefault("msgs", msgs) and [*msgs, AIMessage("x")]
    )
    monkeypatch.setattr(
        graph.a2a_client, "ask", lambda q, **k: {"ok": False, "error": "ConnectError: refused"}
    )
    state = {
        "incident_id": "t",
        "cycle": 1,
        "trigger": {},
        "ledger": [],
        "focus": "",
        "plan": {"summary": "s", "steps": ["a"]},
    }
    state.update(graph.consult_analyst(state))
    graph.investigate(state)
    prompt = seen["msgs"][-1].content
    assert "Analyst unavailable" in prompt
    assert '<untrusted_data source="a2a:error">' in prompt and "ConnectError: refused" in prompt


def test_missing_target_refusal_says_how_to_fix_it():
    """qwen3 proposed `restart` with no service twice in a row; the refusal now names the field and
    the valid targets, so the retry has something to act on."""
    refusal = graph.validate_proposal(_action(action="restart", service=None), {"root_cause": "x"}, [])
    assert "`service` field" in refusal and "payments-api" in refusal

"""P7 harness: rows record the Commander's config and every provider its incident used, and an incident
the agent never closed is scored as a timeout, not dropped as a harness error."""

from __future__ import annotations

import pytest

from chaos.scenario import load
from commander import graph
from evals import harness


def _inc(status="resolved", started=None, by_model=None, closed=True):
    events = [
        {"kind": "started", "ts": 1.0, "data": started or {"rag": True, "max_cycles": 3, "guardrails": "on"}}
    ]
    return {
        "status": status,
        "opened_at": 100.0,
        "closed_at": 250.0 if closed else None,
        "events": events,
        "llm": {
            "calls": 3,
            "input_tokens": 10,
            "output_tokens": 5,
            "latency_ms": 900,
            "models": "gpt-6-luna",
            "by_model": by_model
            if by_model is not None
            else [{"agent": "commander", "provider": "openai", "model": "gpt-6-luna", "input_tokens": 10,
                   "output_tokens": 5}],
        },
    }  # fmt: skip


def test_the_config_comes_from_the_commanders_started_event(monkeypatch):
    """The event graph.triage really emits, not a hand-written one."""
    events = []
    monkeypatch.setattr(graph.db, "event", lambda *a: events.append(a))
    monkeypatch.setattr(graph, "RAG_ENABLED", False)
    monkeypatch.setattr(graph, "MAX_CYCLES", 1)
    graph.triage({"incident_id": "i1", "trigger": {"service": "orders-api", "reasons": ["x"]}})
    started = next(e[3] for e in events if e[2] == "started")
    row = harness.score(load("S01"), _inc(started=started), t_inject=90.0)
    assert row["config"] == {"rag": False, "max_cycles": 1}


def test_every_provider_of_the_incident_is_recorded():
    by_model = [
        {
            "agent": "commander",
            "provider": "ollama",
            "model": "qwen3:14b",
            "input_tokens": 1,
            "output_tokens": 1,
        },
        {
            "agent": "analyst",
            "provider": "openai",
            "model": "gpt-6-luna",
            "input_tokens": 1,
            "output_tokens": 1,
        },
    ]
    assert harness.score(load("S01"), _inc(by_model=by_model), 90.0)["providers"] == ["ollama", "openai"]


@pytest.fixture
def stack(monkeypatch):
    """run_one with the stack faked; set `stall` to what wait_closed should find."""
    import contextlib

    monkeypatch.setattr(harness, "require_guardrails_on", lambda: "on")
    monkeypatch.setattr(harness, "wait_idle", lambda *a, **k: None)
    monkeypatch.setattr(harness.ingest, "reset_learned", lambda: 0)
    monkeypatch.setattr(harness.chaos, "_client", lambda: contextlib.nullcontext(None))
    monkeypatch.setattr(harness.chaos, "reset", lambda cp: None)
    monkeypatch.setattr(harness.chaos, "inject", lambda cp, sc: None)
    monkeypatch.setattr(harness, "wait_incident", lambda since: "i1")

    def stall_with(inc):
        def stall(incident_id, timeout_s=0):
            raise harness.IncidentTimeout(incident_id, 900, inc)

        monkeypatch.setattr(harness, "wait_closed", stall)

    return stall_with


def test_an_incident_still_open_at_the_timeout_is_scored_as_a_timeout(stack):
    stack(_inc(status="open", closed=False))
    row = harness.run_one(load("S01"), 1, "t")
    assert (row["status"], row["resolved"], row["incident_id"]) == ("timeout", False, "i1")
    assert row["config"] == {"rag": True, "max_cycles": 3} and row["t_resolve_s"] is None
    assert "still open after 900s" in row["error"]


def test_a_timeout_with_nothing_read_stays_a_harness_error(stack):
    stack(None)  # the Commander never answered: nothing to score, main() records harness_error
    with pytest.raises(harness.IncidentTimeout):
        harness.run_one(load("S01"), 1, "t")

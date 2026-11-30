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


stack_calls: list[str] = []


@pytest.fixture
def stack(monkeypatch):
    """run_one with the stack faked; set `stall` to what wait_closed should find."""
    import contextlib

    calls = stack_calls
    monkeypatch.setattr(harness, "require_guardrails_on", lambda: "on")
    monkeypatch.setattr(harness, "wait_idle", lambda *a, **k: calls.append("idle"))
    monkeypatch.setattr(harness.ingest, "reset_learned", lambda: calls.append("forget") or 0)
    monkeypatch.setattr(harness.chaos, "_client", lambda: contextlib.nullcontext(None))
    monkeypatch.setattr(harness.chaos, "reset", lambda cp: calls.append("reset"))
    monkeypatch.setattr(harness.chaos, "inject", lambda cp, sc: calls.append("inject"))
    monkeypatch.setattr(harness, "_healthy_after", lambda cp: False)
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
    assert row["system_healthy_after"] is False  # checked however the run ended (was: missing, dropped)


def test_memory_is_forgotten_after_the_reset_right_before_the_fault(stack):
    """A stray incident during the reset once wrote a postmortem back after the harness had forgotten."""
    stack(_inc(status="open", closed=False))
    stack_calls.clear()
    harness.run_one(load("S01"), 1, "t")
    assert stack_calls == ["idle", "reset", "idle", "forget", "inject"]


def test_a_timeout_with_nothing_read_stays_a_harness_error(stack):
    stack(None)  # the Commander never answered: nothing to score, main() records harness_error
    with pytest.raises(harness.IncidentTimeout):
        harness.run_one(load("S01"), 1, "t")


# --- exclusions and health in the report and tables (P7 final review) ------------------------------


def test_a_fresh_run_that_retrieved_learned_memory_is_excluded():
    from evals import report

    stale = {"scenario": "S08", "status": "escalated", "memory": "fresh", "learned_retrieved": True}
    assert report.excluded(stale) == "memory not fresh"
    assert report.excluded({**stale, "memory": "accumulate"}) is None  # the long-term memory experiment
    assert report.excluded({"status": "harness_error"}) == "harness_error"
    md = report.summarize([stale, {"scenario": "S01", "status": "resolved", "resolved": True}])
    assert "Runs: 2 (0 harness errors; 1 excluded, memory not fresh; 0 no incident or timed out)" in md
    assert "| Resolved (agent verdict) | 100% |" in md


@pytest.mark.parametrize(
    "row, want",
    [
        ({"status": "timeout"}, False),  # legacy timeout rows have no check: not shown healthy
        ({"status": "no_incident"}, False),
        ({"status": "timeout", "system_healthy_after": True}, True),
        ({"status": "resolved"}, None),
    ],
)
def test_a_run_without_a_health_check_is_not_counted_healthy(row, want):
    from evals import report

    assert report.healthy_after(row) is want

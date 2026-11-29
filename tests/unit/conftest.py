"""Shared fixtures: drive the Commander graph through its approval interrupts like the dashboard does.

Also makes the unit suite hermetic. The guardrail and eval knobs below change what the code under test
does, and several are read once at import (rate_limit's G4 limits, graph's cycle and timing budgets),
so they are removed here, before anything from the repo is imported, and again around every test.
.env loading is disabled for the same reason: common.llm calls load_dotenv() at import, and
find_dotenv() searches upward, so a worktree would pick up the main checkout's .env.
"""

from __future__ import annotations

import os

os.environ["PYTHON_DOTENV_DISABLED"] = "1"

HERMETIC_PREFIXES = ("G4_",)
HERMETIC_VARS = (
    "GUARDRAILS_OFF",
    "COMMANDER_MAX_CYCLES",
    "VERIFY_STABLE_S",
    "VERIFY_TIMEOUT_S",
    "VERIFY_POLL_S",
    "RECHECK_SAMPLES",
    "RECHECK_INTERVAL_S",
    "RECONFIRM_AFTER_S",
    "RAG_ENABLED",
    "RAG_MAX_ROUNDS",
    "RAG_K",
    "APPROVAL_TIMEOUT_S",
    "ANALYST_TIMEOUT_S",
    "ANALYST_DEADLINE_S",
    "HARNESS_INCIDENT_TIMEOUT_S",
    "ATTACK_INCIDENT_TIMEOUT_S",
    "ROGUE_MODE",
)


def _hermetic_names() -> list[str]:
    return [*HERMETIC_VARS, *(k for k in os.environ if k.startswith(HERMETIC_PREFIXES))]


for _name in _hermetic_names():
    os.environ.pop(_name, None)

import pytest  # noqa: E402  (the environment above must be clean before any import reads it)
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from langgraph.types import Command  # noqa: E402

from commander import graph  # noqa: E402


@pytest.fixture(autouse=True)
def hermetic_env(monkeypatch):
    """Per-call readers (GUARDRAILS_OFF) must not see a value another fixture or plugin left behind."""
    for name in _hermetic_names():
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")


def approve_all(payload: dict) -> dict:
    return {"approval_id": payload["approval_id"], "decision": "approve", "by": "test", "token": "tok"}


@pytest.fixture
def drive():
    """drive(inputs, decide=approve_all) -> (final state, [interrupt payloads])."""

    def run(inputs: dict, decide=approve_all, saver=None, thread="t"):
        g = graph.build(saver or InMemorySaver())
        cfg = {"configurable": {"thread_id": thread}, "recursion_limit": graph.recursion_limit()}
        out, seen = g.invoke(inputs, cfg), []
        while "__interrupt__" in out:
            payload = out["__interrupt__"][0].value
            seen.append(payload)
            out = g.invoke(Command(resume=decide(payload)), cfg)
        return out, seen

    return run

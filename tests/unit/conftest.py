"""Shared fixtures: drive the Commander graph through its approval interrupts like the dashboard does."""

from __future__ import annotations

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from commander import graph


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

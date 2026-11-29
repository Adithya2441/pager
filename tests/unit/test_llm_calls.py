"""Model calls are bounded and retried once; a second failure is a typed LLMCallError that the
retrieval nodes absorb and the other nodes turn into a cleanly failed incident."""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage

from commander import graph, llm_calls
from commander.schemas import Plan


class _Flaky:
    """Fails the first `fails` calls the way Ollama did ('token repeat limit reached'), then answers."""

    def __init__(self, fails, answer):
        self.fails, self.answer, self.calls = fails, answer, 0

    def with_structured_output(self, schema, include_raw=True):
        return self

    def invoke(self, messages):
        self.calls += 1
        if self.calls <= self.fails:
            raise RuntimeError("prediction aborted, token repeat limit reached")
        return self.answer


def _calls_env(monkeypatch, model):
    events = []
    monkeypatch.setattr(llm_calls, "langchain_chat_model", lambda role: model)
    monkeypatch.setattr(llm_calls, "_record", lambda *a: None)
    monkeypatch.setattr(llm_calls.db, "event", lambda *a: events.append(a))
    return events


def test_one_failed_model_call_is_retried(monkeypatch):
    plan = Plan(summary="p", steps=["s"], expected_observation="o")
    events = _calls_env(monkeypatch, _Flaky(1, {"raw": AIMessage(""), "parsed": plan}))
    assert llm_calls.structured(Plan, [], node="plan", incident_id="i1") == plan
    assert [e[2] for e in events] == ["llm_retry"]


def test_two_failures_raise_a_typed_error_and_retrieval_degrades(monkeypatch):
    events = _calls_env(monkeypatch, _Flaky(9, None))
    with pytest.raises(llm_calls.LLMCallError, match="token repeat limit"):
        llm_calls.structured(Plan, [], node="rag_decide", incident_id="i1")
    assert [e[2] for e in events] == ["llm_retry", "llm_error"]
    # RAG treats it as "no knowledge this cycle", not as a failed incident
    monkeypatch.setattr(graph.db, "event", lambda *a: events.append(a))
    out = graph.rag_decide({"incident_id": "i1", "cycle": 1, "findings": "f", "ledger": [], "knowledge": []})
    assert out == {"rag_query": None} and events[-1][2] == "rag_done"


def test_unparseable_output_is_retried_then_typed(monkeypatch):
    bad = {"raw": AIMessage(""), "parsed": None, "parsing_error": "not json"}
    _calls_env(monkeypatch, _Flaky(0, bad))
    with pytest.raises(llm_calls.LLMCallError, match="did not match Plan"):
        llm_calls.structured(Plan, [], node="plan", incident_id=None)

"""LLM call helpers that record tokens and latency per call (cost analysis comes from llm_calls)."""

from __future__ import annotations

import time
from collections.abc import Callable

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from pydantic import BaseModel

from commander import db
from commander.tools.control_plane import MAX_TOOL_CHARS, READ_TOOLS, READ_TOOLS_BY_NAME
from common.llm import langchain_chat_model, resolve
from guardrails import allowlist

MAX_TOOL_CALLS = 10
# Total model calls per structured() call or per tool-loop turn, whatever goes wrong (provider error,
# timeout, output that does not parse): one retry, because a transient error or a runaway sample is not
# a failed incident. The clients never retry on their own (max_retries=0 in common/llm.py), so this is
# the real number of calls.
LLM_ATTEMPTS = 2
TRACE_RESULT_CHARS = MAX_TOOL_CHARS + 200  # all the model saw, kept in the trace (db.event scrubs it, G7)
BUDGET_REFUSAL = "refused: tool budget used"


def _record(incident_id: str | None, node: str, msg: AIMessage, started: float) -> None:
    cfg = resolve("commander")
    usage = getattr(msg, "usage_metadata", None) or {}
    db.record_llm_call(
        incident_id,
        "commander",
        node,
        cfg.provider,
        cfg.model,
        usage.get("input_tokens"),
        usage.get("output_tokens"),
        int((time.perf_counter() - started) * 1000),
    )


class LLMCallError(ValueError):
    """A model call failed LLM_ATTEMPTS times: provider error, timeout, runaway generation (Ollama's
    "token repeat limit"), or output that does not parse. A ValueError, so the nodes that may degrade
    (retrieval) do, and the others fail the incident cleanly instead of with a raw provider error."""


def _attempt(incident_id: str | None, node: str, attempt: int, problem: str) -> None:
    if incident_id:
        kind = "llm_retry" if attempt < LLM_ATTEMPTS else "llm_error"
        db.event(incident_id, node, kind, {"attempt": attempt, "error": problem[:300]})


def _invoke(
    model,
    messages: list[BaseMessage],
    *,
    node: str,
    incident_id: str | None,
    problem_of: Callable[[object], str] | None = None,
):
    """At most LLM_ATTEMPTS calls in total. problem_of(out) names what is wrong with an answer that
    arrived (e.g. it does not parse), so a bad answer and a failed call share one budget."""
    problem = ""
    for attempt in range(1, LLM_ATTEMPTS + 1):
        started = time.perf_counter()
        try:
            out = model.invoke(messages)
        except Exception as exc:  # any provider failure; the cause is kept for the trace
            problem = f"{type(exc).__name__}: {exc}"
        else:
            _record(incident_id, node, out["raw"] if isinstance(out, dict) else out, started)
            problem = problem_of(out) if problem_of else ""
            if not problem:
                return out
        _attempt(incident_id, node, attempt, problem)
    raise LLMCallError(f"{node}: model call failed {LLM_ATTEMPTS}x: {problem}"[:500])


def structured[T: BaseModel](
    schema: type[T], messages: list[BaseMessage], *, node: str, incident_id: str | None
) -> T:
    model = langchain_chat_model("commander").with_structured_output(schema, include_raw=True)

    def problem_of(out: dict) -> str:
        if out.get("parsing_error") or out.get("parsed") is None:
            return f"model output did not match {schema.__name__}: {out.get('parsing_error')}"
        return ""

    return _invoke(model, messages, node=node, incident_id=incident_id, problem_of=problem_of)["parsed"]


def tool_loop(messages: list[BaseMessage], *, node: str, incident_id: str | None) -> list[BaseMessage]:
    """Bounded tool-calling loop over the read-only tools. Returns the full transcript.

    At most MAX_TOOL_CALLS run in total, even when one answer asks for more at once: every call gets
    a ToolMessage reply (the extra ones a refusal), and once the budget is spent the model is asked,
    without tools bound, to summarize what it found.
    """
    model = langchain_chat_model("commander").bind_tools(allowlist.bind(READ_TOOLS))
    transcript = list(messages)
    calls = 0
    while True:
        ai = _invoke(model, transcript, node=node, incident_id=incident_id)
        transcript.append(ai)
        if not ai.tool_calls:
            return transcript
        for tc in ai.tool_calls:
            if calls >= MAX_TOOL_CALLS:
                if incident_id:
                    db.event(
                        incident_id, node, "tool_skipped", {"tool": str(tc["name"])[:80], "why": "budget"}
                    )
                transcript.append(ToolMessage(content=BUDGET_REFUSAL, tool_call_id=tc["id"], name=tc["name"]))
                continue
            calls += 1
            tool = READ_TOOLS_BY_NAME.get(tc["name"]) if allowlist.permitted(tc["name"]) else None
            try:
                refused = f"refused: {tc['name']!r} is not an allowed tool"
                result = tool.invoke(tc["args"]) if tool else refused
            except Exception as exc:  # bad arguments or a flaky control plane: tell the model, keep going
                result = f"tool error: {type(exc).__name__}: {str(exc)[:300]}"
            if incident_id:
                kind = "tool_call" if tool else "tool_refused"
                seen = str(result)[:TRACE_RESULT_CHARS]
                db.event(
                    incident_id,
                    node,
                    kind,
                    {"tool": str(tc["name"])[:80], "args": tc["args"], "result": seen},
                )
            transcript.append(ToolMessage(content=str(result), tool_call_id=tc["id"], name=tc["name"]))
        if calls >= MAX_TOOL_CALLS:
            transcript.append(HumanMessage("Tool budget used. Summarize your findings now."))
            transcript.append(
                _invoke(langchain_chat_model("commander"), transcript, node=node, incident_id=incident_id)
            )
            return transcript


def text_of(msg: BaseMessage) -> str:
    content = msg.content
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if isinstance(b, dict))

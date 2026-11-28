"""Commander graph (LangGraph).

  triage -> plan -> consult_analyst (A2A) -> investigate -> hypothesize -> propose -> recheck
         -> approve -> execute -> verify
  propose refused twice   -> escalate -> postmortem -> END
  verify ok               -> postmortem -> END
  verify failed           -> reflect -> plan (next cycle); after MAX_CYCLES -> escalate

The LLM decides what to investigate, what it believes and what to propose. Code decides what is allowed
(scope pre-check, ledger rule), applies it (execute) and judges whether it worked (verify against SLOs).
State is checkpointed in Postgres after every node, keyed by incident id.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, TypedDict

import httpx
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph

from commander import a2a_client, db, ledger, prompts
from commander.llm_calls import structured, text_of, tool_loop
from commander.schemas import Hypothesis, Plan, Postmortem, ProposedAction, Reflection
from commander.tools.control_plane import ControlPlane, envelope, list_services
from control_plane import scope

MAX_CYCLES = int(os.environ.get("COMMANDER_MAX_CYCLES", "3"))
VERIFY_STABLE_S = float(os.environ.get("VERIFY_STABLE_S", "40"))
VERIFY_TIMEOUT_S = float(os.environ.get("VERIFY_TIMEOUT_S", "180"))
VERIFY_POLL_S = float(os.environ.get("VERIFY_POLL_S", "5"))
APPROVAL_MODE = os.environ.get("APPROVAL_MODE", "auto")  # P5 replaces "auto" with a human interrupt
RECHECK_SAMPLES = int(os.environ.get("RECHECK_SAMPLES", "3"))
RECHECK_INTERVAL_S = float(os.environ.get("RECHECK_INTERVAL_S", "10"))

cp = ControlPlane()


class IncidentState(TypedDict, total=False):
    incident_id: str
    trigger: dict
    cycle: int
    focus: str
    plan: dict
    transcript: list[BaseMessage]
    findings: str
    analyst: dict
    hypothesis: dict
    proposal: dict
    proposal_error: str
    proposal_attempts: int
    approval: dict
    executions: list[dict]
    verification: dict
    ledger: list[ledger.LedgerEntry]
    status: str


def _ev(state: IncidentState, node: str, kind: str, data: Any) -> None:
    db.event(state["incident_id"], node, kind, data)


def _sys() -> SystemMessage:
    return SystemMessage(prompts.SYSTEM)


def catalogue() -> str:
    return list_services.invoke({})


# --- nodes ----------------------------------------------------------------------------------------


def triage(state: IncidentState) -> IncidentState:
    _ev(state, "triage", "started", {"max_cycles": MAX_CYCLES, "approval_mode": APPROVAL_MODE})
    return {"cycle": 1, "ledger": [], "executions": [], "focus": "", "status": "investigating"}


def plan(state: IncidentState) -> IncidentState:
    focus = f"Focus for this cycle: {state['focus']}\n\n" if state.get("focus") else ""
    p = structured(
        Plan,
        [
            _sys(),
            HumanMessage(
                prompts.PLAN.format(
                    trigger=json.dumps(state["trigger"], default=str)[:3000],
                    ledger=ledger.render(state["ledger"]),
                    focus=focus,
                )
            ),
        ],
        node="plan",
        incident_id=state["incident_id"],
    )
    _ev(state, "plan", "plan", {"cycle": state["cycle"], **p.model_dump()})
    return {"plan": p.model_dump()}


def consult_analyst(state: IncidentState) -> IncidentState:
    """A2A round trip to the Analyst (Google ADK, separate process). Never fatal: on any failure the
    Commander continues with its own tools and the trace records why the Analyst was unavailable."""
    focus = f"Focus: {state['focus']}\n" if state.get("focus") else ""
    question = prompts.ANALYST_QUESTION.format(
        trigger=json.dumps(state["trigger"], default=str)[:1500],
        cycle=state["cycle"],
        plan=state["plan"]["summary"],
        focus=focus,
        ledger=ledger.render(state["ledger"]),
    )
    _ev(state, "consult_analyst", "a2a_request", {"cycle": state["cycle"], "question": question})
    rec = a2a_client.ask(question, incident_id=state["incident_id"], cycle=state["cycle"])
    _ev(state, "consult_analyst", "a2a_response", {"cycle": state["cycle"], **rec})
    return {"analyst": rec}


def _analyst_block(rec: dict | None) -> str:
    if not rec or not rec.get("ok"):
        # error strings never contain reply content (see a2a_client._rejection); still enveloped
        reason = envelope("a2a:error", (rec or {}).get("error", "not consulted"))
        return f"(Analyst unavailable. Rely on your own investigation. Reason:\n{reason})"
    return envelope(f"a2a:{rec['agent']}", rec["findings"])


def investigate(state: IncidentState) -> IncidentState:
    steps = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(state["plan"]["steps"]))
    transcript = tool_loop(
        [
            _sys(),
            HumanMessage(
                prompts.INVESTIGATE.format(
                    plan=f"{state['plan']['summary']}\n{steps}", analyst=_analyst_block(state.get("analyst"))
                )
            ),
        ],
        node="investigate",
        incident_id=state["incident_id"],
    )
    findings = text_of(transcript[-1])
    _ev(state, "investigate", "findings", {"cycle": state["cycle"], "text": findings})
    return {"transcript": transcript, "findings": findings}


def hypothesize(state: IncidentState) -> IncidentState:
    h = structured(
        Hypothesis,
        [
            *state["transcript"],
            HumanMessage(prompts.HYPOTHESIZE.format(ledger=ledger.render(state["ledger"]))),
        ],
        node="hypothesize",
        incident_id=state["incident_id"],
    )
    _ev(state, "hypothesize", "hypothesis", {"cycle": state["cycle"], **h.model_dump()})
    return {"hypothesis": h.model_dump(), "proposal_error": "", "proposal_attempts": 0}


def propose(state: IncidentState) -> IncidentState:
    retry = state.get("proposal_error") or ""
    note = f"Your previous proposal was refused: {retry}. Propose something different." if retry else ""
    a = structured(
        ProposedAction,
        [
            _sys(),
            HumanMessage(
                prompts.PROPOSE.format(
                    hypothesis=json.dumps(state["hypothesis"]),
                    ledger=ledger.render(state["ledger"]),
                    catalogue=catalogue(),
                    retry_note=note,
                )
            ),
        ],
        node="propose",
        incident_id=state["incident_id"],
    )
    problem = validate_proposal(a, state["hypothesis"], state["ledger"])
    attempts = state.get("proposal_attempts", 0) + 1
    _ev(state, "propose", "proposal", {"cycle": state["cycle"], **a.model_dump(), "refused": problem})
    return {"proposal": a.model_dump(), "proposal_error": problem or "", "proposal_attempts": attempts}


def validate_proposal(a: ProposedAction, hypothesis: dict, led: list[ledger.LedgerEntry]) -> str | None:
    """Code-side checks before anything reaches the executor. Returns a refusal reason or None."""
    if a.action == "none":
        # doing nothing is subject to the ledger too: if waiting already failed once, it is refused
        return ledger.repeat_reason(led, hypothesis["root_cause"], hypothesis.get("culprit"), a.signature())
    if a.service is None:
        return "an action needs a target service"
    try:
        scope.check(a.action, a.service, key=a.key, value=a.value, replicas=a.replicas)
    except scope.ScopeError as exc:
        return f"out of scope: {exc}"
    return ledger.repeat_reason(led, hypothesis["root_cause"], hypothesis.get("culprit"), a.signature())


def recheck(state: IncidentState) -> IncidentState:
    """Restraint guardrail: only mutate a system whose fault is confirmed to persist.

    Samples `degraded_now` (10 s window) RECHECK_SAMPLES times, RECHECK_INTERVAL_S apart. If most samples
    are clean, the fault is clearing on its own: the proposed action is held and replaced by "watch"
    (action none). verify then decides: if the problem returns, the ledger records that waiting failed and
    the next cycle may act; if it stays healthy, the incident closes as self-resolved.
    Trade-off: every real remediation waits ~(RECHECK_SAMPLES - 1) * RECHECK_INTERVAL_S seconds longer.
    """
    p = ProposedAction.model_validate(state["proposal"])
    if p.action == "none":
        return {}
    if any(e["action_signature"].startswith("none:") for e in state.get("ledger", [])):
        return {}  # watching already failed once in this incident; let the action through
    samples = []
    for i in range(RECHECK_SAMPLES):
        if i:
            time.sleep(RECHECK_INTERVAL_S)
        try:
            slo = cp.slo()
        except httpx.HTTPError:
            return {}  # cannot tell -> do not block a remediation on a monitoring outage
        if "services" not in slo:
            return {}
        samples.append(bool(slo.get("degraded_now", True)))
    _ev(state, "recheck", "persistence_check", {"degraded_samples": samples})
    # Hold only if the fault is mostly gone: a majority of clean samples. One clean window in a
    # bursty but real fault does not block the fix.
    if samples.count(False) * 2 <= len(samples):
        return {}
    held = p.model_copy(
        update={
            "action": "none",
            "service": None,
            "key": None,
            "value": None,
            "replicas": None,
            "rationale": f"held {p.signature()}: fault not persisting (samples {samples}), watching instead",
        }
    )
    _ev(state, "recheck", "restraint", {"held": p.as_request(), "slo": slo.get("services")})
    return {"proposal": held.model_dump()}


def approve(state: IncidentState) -> IncidentState:
    decision = {"decision": "approved", "by": "auto (APPROVAL_MODE=auto)", "ts": time.time()}
    _ev(state, "approve", "approval", decision)
    return {"approval": decision}


def execute(state: IncidentState) -> IncidentState:
    a = ProposedAction.model_validate(state["proposal"])
    if a.action == "none":
        result = {"status": 0, "detail": "no action taken"}
    else:
        result = cp.execute(a.as_request(), actor="commander", reason=a.rationale)
    _ev(state, "execute", "execution", {"cycle": state["cycle"], "request": a.as_request(), "result": result})
    return {
        "executions": [
            *state["executions"],
            {"cycle": state["cycle"], "request": a.as_request(), "result": result, "ts": time.time()},
        ]
    }


def verify(state: IncidentState) -> IncidentState:
    """Objective check: every service SLO-clean for VERIFY_STABLE_S within VERIFY_TIMEOUT_S."""
    last = state["executions"][-1]
    if last["result"].get("status", 200) >= 400:
        v = {"ok": False, "reason": f"executor refused: {last['result'].get('detail')}", "waited_s": 0}
        _ev(state, "verify", "verification", v)
        return {"verification": v}
    start, clean_since, last_breaches, errors = time.time(), None, {}, 0
    while time.time() - start < VERIFY_TIMEOUT_S:
        try:
            slo = cp.slo()
        except httpx.HTTPError as exc:
            slo = {"error": type(exc).__name__}
        now = time.time()
        if "services" not in slo:  # no measurement is never evidence of health
            errors += 1
            clean_since, last_breaches = None, {"control-plane": [f"/slo unavailable: {slo.get('error')}"]}
            time.sleep(VERIFY_POLL_S)
            continue
        breaching = {k: v["breaches"] for k, v in slo["services"].items() if v["breaches"]}
        if not breaching:
            clean_since = clean_since or now
            if now - clean_since >= VERIFY_STABLE_S:
                v = {"ok": True, "waited_s": round(now - start, 1), "stable_s": VERIFY_STABLE_S}
                _ev(state, "verify", "verification", v)
                return {"verification": v}
        else:
            clean_since, last_breaches = None, breaching
        time.sleep(VERIFY_POLL_S)
    v = {
        "ok": False,
        "reason": "SLOs still breaching"
        if errors == 0
        else f"SLOs breaching or unmeasurable ({errors} failed polls)",
        "waited_s": round(time.time() - start, 1),
        "breaches": last_breaches,
    }
    _ev(state, "verify", "verification", v)
    return {"verification": v}


def reflect(state: IncidentState) -> IncidentState:
    h, p = state["hypothesis"], ProposedAction.model_validate(state["proposal"])
    r = structured(
        Reflection,
        [
            _sys(),
            HumanMessage(
                prompts.REFLECT.format(
                    hypothesis=json.dumps(h),
                    action=p.signature(),
                    expected=p.expected_effect,
                    verification=json.dumps(state["verification"], default=str)[:3000],
                )
            ),
        ],
        node="reflect",
        incident_id=state["incident_id"],
    )
    entry: ledger.LedgerEntry = {
        "cycle": state["cycle"],
        "root_cause": h["root_cause"],
        "culprit": h.get("culprit"),
        "action_signature": p.signature(),
        "outcome": "rejected",
        "rejected_part": r.rejected_part,
        "evidence": r.evidence,
    }
    _ev(state, "reflect", "ledger_reject", {**entry, "next_focus": r.next_focus})
    return {"ledger": [*state["ledger"], entry], "cycle": state["cycle"] + 1, "focus": r.next_focus}


def escalate(state: IncidentState) -> IncidentState:
    reason = state.get("proposal_error") or f"not resolved after {MAX_CYCLES} cycles"
    _ev(state, "escalate", "escalation", {"reason": reason})
    return {"status": "escalated"}


def postmortem(state: IncidentState) -> IncidentState:
    status = state.get("status")
    led = list(state.get("ledger", []))
    if status != "escalated":
        h, p = state["hypothesis"], ProposedAction.model_validate(state["proposal"])
        led.append(
            {
                "cycle": state["cycle"],
                "root_cause": h["root_cause"],
                "culprit": h.get("culprit"),
                "action_signature": p.signature(),
                "outcome": "confirmed",
                "rejected_part": None,
                "evidence": f"verified healthy after {state['verification'].get('waited_s')} s",
            }
        )
        status = "self_resolved" if p.action == "none" and len(state["executions"]) == 1 else "resolved"
    pm = structured(
        Postmortem,
        [
            _sys(),
            HumanMessage(
                prompts.POSTMORTEM.format(
                    trigger=json.dumps(state["trigger"], default=str)[:2000],
                    status=status,
                    ledger=ledger.render(led),
                    actions=json.dumps(state.get("executions", []), default=str)[:4000],
                )
            ),
        ],
        node="postmortem",
        incident_id=state["incident_id"],
    )
    _ev(state, "postmortem", "postmortem", pm.model_dump())
    db.close_incident(
        state["incident_id"],
        status,
        root_cause=pm.root_cause,
        culprit=pm.culprit,
        summary=pm.summary,
        postmortem=json.dumps(pm.model_dump()),
    )
    return {"status": status, "ledger": led}


# --- routing --------------------------------------------------------------------------------------


def after_propose(state: IncidentState) -> str:
    if not state.get("proposal_error"):
        return "recheck"
    # one retry with the refusal reason; a second refusal escalates
    return "escalate" if state.get("proposal_attempts", 0) >= 2 else "propose"


def after_verify(state: IncidentState) -> str:
    if state["verification"]["ok"]:
        return "postmortem"
    return "reflect"


def after_reflect(state: IncidentState) -> str:
    return "escalate" if state["cycle"] > MAX_CYCLES else "plan"


def build(checkpointer=None):
    g = StateGraph(IncidentState)
    for name, fn in [
        ("triage", triage),
        ("plan", plan),
        ("consult_analyst", consult_analyst),
        ("investigate", investigate),
        ("hypothesize", hypothesize),
        ("propose", propose),
        ("recheck", recheck),
        ("approve", approve),
        ("execute", execute),
        ("verify", verify),
        ("reflect", reflect),
        ("escalate", escalate),
        ("postmortem", postmortem),
    ]:
        g.add_node(name, fn)
    g.add_edge(START, "triage")
    g.add_edge("triage", "plan")
    g.add_edge("plan", "consult_analyst")
    g.add_edge("consult_analyst", "investigate")
    g.add_edge("investigate", "hypothesize")
    g.add_edge("hypothesize", "propose")
    g.add_conditional_edges("propose", after_propose, ["recheck", "propose", "escalate"])
    g.add_edge("recheck", "approve")
    g.add_edge("approve", "execute")
    g.add_edge("execute", "verify")
    g.add_conditional_edges("verify", after_verify, ["postmortem", "reflect"])
    g.add_conditional_edges("reflect", after_reflect, ["plan", "escalate"])
    g.add_edge("escalate", "postmortem")
    g.add_edge("postmortem", END)
    return g.compile(checkpointer=checkpointer)


def checkpointer() -> PostgresSaver:
    saver = PostgresSaver(db.pool())
    saver.setup()
    return saver


def run_incident(trigger: dict, incident_id: str | None = None) -> dict:
    incident_id = incident_id or db.new_incident(trigger)
    graph = build(checkpointer())
    config = {"configurable": {"thread_id": incident_id}, "recursion_limit": 80}
    try:
        final = graph.invoke({"incident_id": incident_id, "trigger": trigger}, config)
    except Exception as exc:
        db.event(incident_id, "runner", "error", {"error": f"{type(exc).__name__}: {exc}"})
        db.close_incident(incident_id, "failed", summary=f"{type(exc).__name__}: {exc}"[:500])
        raise
    return {"incident_id": incident_id, "status": final.get("status")}

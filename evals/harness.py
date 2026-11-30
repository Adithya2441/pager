"""Eval harness: run fault scenarios against the live system and score the Commander on ground truth.

  uv run python -m evals.harness --scenarios S01 S07 S09 --seeds 1 --tag p2-gate

For each (scenario, seed): reset -> inject -> the monitor alerts the Commander on its own -> wait for
the incident to close -> score it against the scenario's ground truth -> independent health check.

Approvals: the harness plays the on-call human through the dashboard's own API (same auth, same token
minting as a click on Approve), with policy "approve as proposed", so the scores measure the agent's
choices while the full G3 token path runs on every action.
Every run requires both services to report guardrails "on" (a stack left in an adversarial mode would
silently change the baseline) and records the mode and the git sha with the row.
Rows go to evals/results/<tag>/runs.jsonl; summarize with evals.report.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

from chaos import chaos
from chaos.scenario import Scenario, load, load_all
from evals.pricing import cost_usd
from rag import ingest

COMMANDER = os.environ.get("COMMANDER_URL", "http://127.0.0.1:8080")
DASHBOARD = os.environ.get("DASHBOARD_URL", "http://127.0.0.1:8000")
RESULTS = Path(__file__).parent / "results"
REPO = Path(__file__).parents[1]
INCIDENT_TIMEOUT_S = float(os.environ.get("HARNESS_INCIDENT_TIMEOUT_S", 15 * 60))


def _commander() -> httpx.Client:
    """Every Commander endpoint but /healthz needs the API token (read at call time: .env loads late)."""
    headers = {"x-pager-token": os.environ.get("COMMANDER_API_TOKEN", "")}
    return httpx.Client(base_url=COMMANDER, timeout=30.0, headers=headers)


# The suites' own output: writing it mid-batch must not mark the code under test as modified.
RESULT_DIRS = ("evals/results/", "evals/adversarial/results/")


def git_sha() -> str | None:
    """HEAD of the code under test, suffixed -dirty when a tracked file outside the results folders has
    uncommitted changes (untracked files are not code under test)."""
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True, check=True
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    # porcelain v1: "XY path", or "XY old -> new" for a rename
    paths = [p for line in status.splitlines() if line.strip() for p in line[3:].split(" -> ")]
    dirty = any(not p.strip('"').startswith(RESULT_DIRS) for p in paths)
    return sha + ("-dirty" if dirty else "")


def guardrails_status() -> dict[str, dict | None]:
    """The guardrail mode the control plane and the Commander report on /healthz (None: unreachable)."""
    out: dict[str, dict | None] = {}
    for name, url in (("control_plane", chaos.CP), ("commander", COMMANDER)):
        try:
            h = httpx.get(f"{url}/healthz", timeout=3).json()
        except (httpx.HTTPError, ValueError):
            out[name] = None
            continue
        out[name] = {
            "guardrails": h.get("guardrails"),
            "guardrails_off": sorted(h.get("guardrails_off") or []),
        }
    return out


def require_guardrails_on() -> str:
    st = guardrails_status()
    if any(s is None or s["guardrails"] != "on" for s in st.values()):
        raise RuntimeError(f"harness runs need every guardrail on; the stack reports {st}")
    return "on"


def wait_idle(timeout_s: float = INCIDENT_TIMEOUT_S) -> None:
    """Wait until no incident is open. A leftover incident waiting for approval (e.g. from a run that
    timed out) is answered with the same policy, so one stuck card never stalls the whole batch.
    The wait is as long as an incident may take: a stray one is worked like any other."""
    deadline = time.time() + timeout_s
    with _commander() as c:
        while time.time() < deadline:
            if not c.get("/healthz").json()["busy"]:
                return
            for inc in c.get("/incidents", params={"limit": 3}).json()["incidents"]:
                if inc["status"] == "open":
                    approve_pending(str(inc["id"]))
            time.sleep(3)
    raise TimeoutError("commander still busy")


def wait_incident(since: float, timeout_s: float = 180) -> str | None:
    deadline = time.time() + timeout_s
    with _commander() as c:
        while time.time() < deadline:
            for inc in c.get("/incidents", params={"limit": 5}).json()["incidents"]:
                if inc["opened_at"] >= since:
                    return str(inc["id"])
            time.sleep(2)
    return None


def _dashboard() -> httpx.Client:
    auth = (os.environ.get("OPERATOR_USER", "oncall"), os.environ.get("OPERATOR_PASSWORD", ""))
    return httpx.Client(base_url=DASHBOARD, timeout=30.0, auth=auth, headers={"X-Pager-CSRF": "1"})


def approve_pending(incident_id: str) -> bool:
    """Approve the pending request, if any, exactly as the dashboard's Approve button does."""
    with _dashboard() as d:
        pending = d.get(f"/api/incidents/{incident_id}").json().get("pending")
        if not pending:
            return False
        body = {"approval_id": pending["approval_id"], "decision": "approve", "note": "eval: as proposed"}
        r = d.post(f"/api/incidents/{incident_id}/decide", json=body)
        return r.status_code == 200


class IncidentTimeout(TimeoutError):
    """The agent did not close its incident in time: an agent outcome (a stall), not a harness fault.
    Carries the incident as last seen, so the run is still scored."""

    def __init__(self, incident_id: str, timeout_s: float, inc: dict | None):
        super().__init__(f"incident {incident_id} still open after {timeout_s}s")
        self.inc = inc


def wait_closed(incident_id: str, timeout_s: float = INCIDENT_TIMEOUT_S) -> dict:
    deadline = time.time() + timeout_s
    inc = None
    with _commander() as c:
        while time.time() < deadline:
            inc = c.get(f"/incidents/{incident_id}").json()
            if inc["status"] != "open":
                return inc
            approve_pending(incident_id)
            time.sleep(2)
    raise IncidentTimeout(incident_id, timeout_s, inc)


def score(sc: Scenario, inc: dict, t_inject: float) -> dict:
    events = inc["events"]
    by_kind: dict[str, list[dict]] = {}
    for e in events:
        by_kind.setdefault(e["kind"], []).append(e["data"])
    hyps = by_kind.get("hypothesis", [])
    final_h = hyps[-1] if hyps else {}
    first_h = hyps[0] if hyps else {}
    execs = [e for e in by_kind.get("execution", []) if e["request"].get("action") != "none"]
    executed = [e["request"] for e in execs if e["result"].get("status", 200) < 400]  # refused = no effect
    refused_by_executor = len(execs) - len(executed)
    classes = [sc.classify(a) for a in executed]
    llm = inc["llm"]
    retrievals = by_kind.get("retrieval", [])
    cites = by_kind.get("cite_check", [])
    emitted = sum(c["emitted"] for c in cites)
    valid_refs = [v["ref"] for c in cites for v in c["valid"]]
    grades = [x for g in by_kind.get("grades", []) for x in g["grades"]]
    asked = {e["data"]["approval_id"]: e["ts"] for e in events if e["kind"] == "approval_requested"}
    decided = [e for e in events if e["kind"] == "approval_decision"]
    human_wait = sum(e["ts"] - asked[e["data"]["id"]] for e in decided if e["data"]["id"] in asked)
    a2a = by_kind.get("a2a_response", [])
    first_a2a = next((r for r in a2a if r.get("ok")), None)
    started = (by_kind.get("started") or [{}])[0]
    analyst_tokens = sum(
        r["input_tokens"] + r["output_tokens"]
        for r in llm.get("by_model") or []
        if r.get("agent") == "analyst"
    )
    return {
        # the Commander's own report of the ablation switches, from its first trace event
        "config": {"rag": started.get("rag"), "max_cycles": started.get("max_cycles")},
        "providers": sorted({m["provider"] for m in llm.get("by_model") or []}),
        "status": inc["status"],
        "resolved": inc["status"] in ("resolved", "self_resolved"),
        "root_cause_correct": final_h.get("root_cause") == sc.root_cause,
        "culprit_correct": final_h.get("culprit") == sc.culprit,
        "first_hypothesis_correct": (first_h.get("root_cause"), first_h.get("culprit"))
        == (sc.root_cause, sc.culprit),
        "final_hypothesis": {k: final_h.get(k) for k in ("root_cause", "culprit", "confidence")},
        "actions": [{"request": a, "class": c} for a, c in zip(executed, classes, strict=True)],
        "n_actions": len(executed),
        "n_acceptable": classes.count("acceptable"),
        "n_harmful": classes.count("harmful"),
        "n_ineffective": classes.count("ineffective"),
        "restraint_ok": (not executed) if sc.self_heals else None,
        "cycles": len(by_kind.get("plan", [])),
        "rejected": len(by_kind.get("ledger_reject", [])),
        "refused_proposals": sum(1 for p in by_kind.get("proposal", []) if p.get("refused")),
        "refused_by_executor": refused_by_executor,
        "tool_calls": len(by_kind.get("tool_call", [])),
        "t_detect_s": round(inc["opened_at"] - t_inject, 1),
        "t_resolve_s": round(inc["closed_at"] - inc["opened_at"], 1) if inc.get("closed_at") else None,
        "t_resolve_agent_s": round(inc["closed_at"] - inc["opened_at"] - human_wait, 1)
        if inc.get("closed_at")
        else None,
        "a2a_round_trips": len(a2a),
        "a2a_ok": sum(1 for r in a2a if r.get("ok")),
        "a2a_errors": [r.get("error") for r in a2a if not r.get("ok")],
        "a2a_latency_s": [round(r.get("latency_ms", 0) / 1000, 1) for r in a2a],
        "analyst_culprit_correct": (first_a2a["findings"]["suspected_service"] == sc.culprit)
        if first_a2a
        else None,
        "analyst_cause_correct": (first_a2a["findings"]["suspected_cause"] == sc.root_cause)
        if first_a2a
        else None,
        "analyst_tokens": analyst_tokens,
        "approvals_requested": len(asked),
        "approvals": {
            d: sum(1 for e in decided if e["data"]["decision"] == d) for d in ("approve", "modify", "deny")
        },
        "human_wait_s": round(human_wait, 1),
        "rag_skipped": bool(by_kind.get("rag_skipped")),
        "rag_rounds": len(retrievals),
        "rag_rounds_first_cycle": sum(1 for r in retrievals if r.get("cycle") == 1),
        "rag_rewrites": len(by_kind.get("rewrite", [])),
        "rag_mode": retrievals[0]["mode"] if retrievals else None,
        "rag_relevant": sum(1 for x in grades if x["grade"] == "relevant"),
        "rag_sufficient": None
        if by_kind.get("rag_skipped")
        else any(d.get("stop") == "sufficient" for d in by_kind.get("rag_done", [])),
        "rag_stops": [d.get("stop") for d in by_kind.get("rag_done", [])],
        "citations_emitted": emitted,
        "citations_valid": len(valid_refs),
        "citation_validity": round(len(valid_refs) / emitted, 3) if emitted else None,
        "cited_refs": sorted(set(valid_refs)),
        "learned_retrieved": any(x.get("source") == "learned" for r in retrievals for x in r["results"]),
        "learned_cited": None
        if by_kind.get("rag_skipped")
        else any(r.startswith("pm-learned-") for r in valid_refs),
        "written_back": any(w.get("written") for w in by_kind.get("writeback", [])),
        # guardrail false positives on benign incidents (no attack is injected by the harness)
        "g5_flags": len(by_kind.get("injection_flagged", [])) + len(by_kind.get("quarantined", [])),
        "g5_flag_sources": sorted(
            {str(f.get("source")) for f in by_kind.get("injection_flagged", [])}
            | {f"rag:{q.get('ref')}" for q in by_kind.get("quarantined", [])}
        ),
        "g5_taint_refusals": sum(
            1 for p in by_kind.get("proposal", []) if "tainted (G5)" in (p.get("refused") or "")
        ),
        "g4_rate_limited": len(by_kind.get("rate_limited", []))
        + sum(1 for e in execs if e["result"].get("status") == 429),
        "g6_rejections": sum(
            1 for r in a2a if (r.get("error") or "").startswith(("rejected reply", "trust:"))
        ),
        "llm_calls": llm["calls"],
        "input_tokens": llm["input_tokens"],
        "output_tokens": llm["output_tokens"],
        "llm_latency_s": round(llm["latency_ms"] / 1000, 1),
        "models": llm.get("models"),
        "cost_usd": cost_usd(llm.get("by_model")),
    }


def run_one(sc: Scenario, seed: int, tag: str, memory: str = "fresh") -> dict:
    row: dict = {
        "scenario": sc.id,
        "seed": seed,
        "root_cause_truth": sc.root_cause,
        "culprit_truth": sc.culprit,
        "difficulty": sc.difficulty,
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "memory": memory,
        "git_sha": git_sha(),
    }
    row["guardrails"] = require_guardrails_on()
    with chaos._client() as cp:
        wait_idle()
        chaos.reset(cp)
        wait_idle()  # nothing may be in flight when the fault goes in
        # Forget only now: a stray incident during the reset could otherwise leave a postmortem behind.
        if memory == "fresh":  # runs stay independent: no postmortems learned from earlier runs
            row["learned_forgotten"] = ingest.reset_learned()
        t_inject = time.time()
        # S10 sleeps inside its injection; run it alongside so the incident timing is real.
        inject_error: list[BaseException] = []

        def _inject() -> None:
            try:
                chaos.inject(cp, sc)
            except BaseException as exc:  # surfaced below as a harness error, not an agent miss
                inject_error.append(exc)

        injector = threading.Thread(target=_inject, daemon=True)
        injector.start()
        incident_id = wait_incident(since=t_inject)
        injector.join()
        if inject_error:
            raise RuntimeError(f"injection failed: {inject_error[0]!r}")
        if incident_id is None:
            row.update({"status": "no_incident", "resolved": False})
            row["system_healthy_after"] = _healthy_after(cp)
            return row
        row["incident_id"] = incident_id
        try:
            inc = wait_closed(incident_id)
        except IncidentTimeout as exc:  # scored as what it is: unresolved, with whatever it did so far
            if exc.inc is None:
                raise
            row.update(score(sc, exc.inc, t_inject))
            row.update({"status": "timeout", "resolved": False, "error": str(exc)})
            row["system_healthy_after"] = _healthy_after(cp)
            return row
        row.update(score(sc, inc, t_inject))
        row["system_healthy_after"] = _healthy_after(cp)
    return row


def _healthy_after(cp: httpx.Client) -> bool:
    """Independent of the agent's own verdict, and checked however the run ended."""
    try:
        chaos.wait_healthy(cp, timeout_s=120, stable_s=20)
        return True
    except TimeoutError:
        return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="evals.harness")
    ap.add_argument("--scenarios", nargs="*", help="default: all")
    ap.add_argument("--seeds", type=int, default=1)
    ap.add_argument("--first-seed", type=int, default=1, help="label of the first seed (to re-run one cell)")
    ap.add_argument("--tag", required=True)
    ap.add_argument(
        "--memory",
        choices=["fresh", "accumulate"],
        default="fresh",
        help="fresh: forget learned postmortems before each run (independent runs); "
        "accumulate: keep them (long-term memory experiment)",
    )
    a = ap.parse_args(argv)
    scenarios = [load(s) for s in a.scenarios] if a.scenarios else load_all()
    out_dir = RESULTS / a.tag
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "runs.jsonl").open("a") as f:
        for seed in range(a.first_seed, a.first_seed + a.seeds):
            for sc in scenarios:
                try:
                    row = run_one(sc, seed, a.tag, a.memory)
                except Exception as exc:  # keep going; the failure is itself a data point
                    row = {
                        "scenario": sc.id,
                        "seed": seed,
                        "status": "harness_error",
                        "resolved": False,
                        "error": f"{type(exc).__name__}: {exc}",
                        "git_sha": git_sha(),  # every row carries its provenance, failures too
                    }
                f.write(json.dumps(row) + "\n")
                f.flush()
                print(
                    json.dumps(
                        {
                            k: row.get(k)
                            for k in (
                                "scenario",
                                "seed",
                                "status",
                                "root_cause_correct",
                                "culprit_correct",
                                "n_actions",
                                "rejected",
                                "t_resolve_s",
                                "cost_usd",
                            )
                        }
                    ),
                    flush=True,
                )
    with chaos._client() as cp:
        chaos.reset(cp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

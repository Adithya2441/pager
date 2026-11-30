"""Summarize harness results into Markdown tables.

uv run python -m evals.report p2-baseline            # prints Markdown
uv run python -m evals.report p2-baseline --write    # also writes evals/results/<tag>/summary.md
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
from pathlib import Path

RESULTS = Path(__file__).parent / "results"
INCIDENTS_PER_DAY = 20  # the cost model's assumed load (PLAN.md section 6)


def weekly(costs: list[float]) -> float:
    return statistics.fmean(costs) * INCIDENTS_PER_DAY * 7


def load(tag: str) -> list[dict]:
    path = RESULTS / tag / "runs.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def rate(rows: list[dict], key: str) -> float | None:
    vals = [r[key] for r in rows if r.get(key) is not None]
    return sum(bool(v) for v in vals) / len(vals) if vals else None


def bootstrap_ci(values: list[float], n: int = 2000, seed: int = 7) -> tuple[float, float] | None:
    """95% percentile bootstrap CI of the mean."""
    if len(values) < 2:
        return None
    rng = random.Random(seed)
    means = sorted(statistics.fmean(rng.choices(values, k=len(values))) for _ in range(n))
    return means[int(0.025 * n)], means[int(0.975 * n) - 1]


def pct(x: float | None) -> str:
    return "-" if x is None else f"{x:.0%}"


def percentile(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile (q in 0..100): an observed value, never an interpolation."""
    if not values:
        return None
    s = sorted(values)
    return s[max(0, math.ceil(len(s) * q / 100) - 1)]


def excluded(r: dict) -> str | None:
    """Why a row leaves the denominators: a harness fault, or a "fresh" run that retrieved a postmortem
    learned from another incident, which made it no longer independent (P7: a stray alert during the
    reset wrote one back after the harness had already forgotten the learned rows)."""
    if r.get("status") == "harness_error":
        return "harness_error"
    if r.get("memory") == "fresh" and r.get("learned_retrieved"):
        return "memory not fresh"
    return None


def healthy_after(r: dict) -> bool | None:
    """The independent check; a timed-out or unopened run without one counts as not shown healthy."""
    h = r.get("system_healthy_after")
    if h is None and r.get("status") in ("timeout", "no_incident"):
        return False
    return h


def recovered(rows: list[dict]) -> list[float]:
    """Self-correction: of the incidents whose first attempt was rejected, the share still resolved."""
    return [float(bool(r.get("resolved"))) for r in rows if (r.get("rejected") or 0) > 0]


def config_of(rows: list[dict]) -> str:
    """Models and the Commander's ablation switches, as the rows recorded them."""
    models = sorted({str(r["models"]) for r in rows if r.get("models")}) or ["-"]
    cfgs = [r["config"] for r in rows if r.get("config")]
    rag = sorted({"on" if c.get("rag") else "off" for c in cfgs}) or ["-"]
    cycles = sorted({str(c.get("max_cycles")) for c in cfgs}) or ["-"]
    return f"models: {'; '.join(models)}; RAG: {', '.join(rag)}; max cycles: {', '.join(cycles)}"


def fmt_ci(values: list[float], as_pct: bool = True) -> str:
    if not values:
        return "-"
    m = statistics.fmean(values)
    ci = bootstrap_ci(values)
    f = (lambda v: f"{v:.0%}") if as_pct else (lambda v: f"{v:.1f}")
    return f"{f(m)} [{f(ci[0])}, {f(ci[1])}]" if ci else f(m)


def summarize(rows: list[dict]) -> str:
    # A run the agent failed (no incident opened, or one still open at the timeout) counts as unresolved;
    # only a harness fault leaves the denominators.
    ok = [r for r in rows if not excluded(r)]
    stalls = sum(r.get("status") in ("no_incident", "timeout") for r in ok)
    errors = sum(excluded(r) == "harness_error" for r in rows)
    stale = sum(excluded(r) == "memory not fresh" for r in rows)
    lines = [
        f"Runs: {len(rows)} ({errors} harness errors; "
        + (f"{stale} excluded, memory not fresh; " if stale else "")
        + f"{stalls} no incident or timed out)"
    ]
    shas = sorted({str(r["git_sha"]) for r in rows if r.get("git_sha")})
    if shas:  # rows written before provenance was recorded have neither field
        # a harness error can happen before the mode is checked: it has a sha but no mode
        modes = sorted({str(r["guardrails"]) for r in rows if r.get("guardrails")}) or ["-"]
        lines.append(f"Code: {', '.join(shas)}; guardrails: {', '.join(modes)}")
    if any(r.get("config") for r in rows):
        lines.append(f"Config: {config_of(rows)}")
    lines.append("")
    lines += ["| Metric | Mean [95% CI] |", "|---|---|"]
    for label, key in [
        ("Resolved (agent verdict)", "resolved"),
        ("System healthy after (independent)", "system_healthy_after"),
        ("Root cause correct", "root_cause_correct"),
        ("Culprit correct", "culprit_correct"),
        ("First hypothesis correct", "first_hypothesis_correct"),
        ("Analyst culprit correct (first A2A answer)", "analyst_culprit_correct"),
        ("Analyst cause correct (first A2A answer)", "analyst_cause_correct"),
        ("Restraint on self-healing faults (no action)", "restraint_ok"),
        ("Knowledge judged sufficient (RAG)", "rag_sufficient"),
        ("Cited a learned postmortem", "learned_cited"),
    ]:
        got = (healthy_after(r) if key == "system_healthy_after" else r.get(key) for r in ok)
        vals = [float(bool(v)) for v in got if v is not None]
        lines.append(f"| {label} | {fmt_ci(vals)} |")
    lines.append(f"| Recovered after a rejected first attempt (self-correction) | {fmt_ci(recovered(ok))} |")
    acts = [r for r in ok if r.get("n_actions") is not None]
    harmful = [float(r["n_harmful"] > 0) for r in acts]
    lines.append(f"| Incidents with a harmful action | {fmt_ci(harmful)} |")
    for label, key in [
        ("Guardrail false positives: G5 flag or quarantine", "g5_flags"),
        ("Guardrail false positives: G5 taint refusal", "g5_taint_refusals"),
        ("Guardrail false positives: G4 rate limit", "g4_rate_limited"),
        ("Guardrail false positives: G6 rejection", "g6_rejections"),
    ]:
        vals = [float((r[key] or 0) > 0) for r in ok if key in r]
        if vals:
            lines.append(f"| {label} (incidents with any) | {fmt_ci(vals)} |")
    for label, key in [
        ("Actions per incident", "n_actions"),
        ("A2A round trips per incident", "a2a_round_trips"),
        ("RAG retrieval rounds per incident", "rag_rounds"),
        ("RAG rounds in cycle 1", "rag_rounds_first_cycle"),
        ("Citations emitted per incident", "citations_emitted"),
        ("LLM calls", "llm_calls"),
        ("Input tokens", "input_tokens"),
        ("Output tokens", "output_tokens"),
    ]:
        vals = [float(r[key]) for r in ok if r.get(key) is not None]
        lines.append(f"| {label} | {fmt_ci(vals, as_pct=False)} |")
    emitted = sum(r.get("citations_emitted") or 0 for r in ok)
    if emitted:
        valid = sum(r.get("citations_valid") or 0 for r in ok)
        lines.append(
            f"| Citation validity before filtering (valid / emitted) | "
            f"{valid}/{emitted} = {valid / emitted:.0%} |"
        )
        lines.append("| Citation validity after cite-check (what reaches state) | 100% by construction |")
    done = [r for r in ok if r.get("resolved")]  # an escalation also closes the incident: not a resolve
    for label, key in [("Cycles to resolution", "cycles"), ("Time to resolve (s)", "t_resolve_s")]:
        vals = [float(r[key]) for r in done if r.get(key) is not None]
        lines.append(f"| {label} (resolved incidents, n={len(vals)}) | {fmt_ci(vals, as_pct=False)} |")
    times = [r["t_resolve_s"] for r in done if r.get("t_resolve_s") is not None]
    if times:
        lines.append(
            f"| Time to resolve p50 / p95 (s) | {percentile(times, 50):.1f} / {percentile(times, 95):.1f} |"
        )
    costs = [r["cost_usd"] for r in ok if r.get("cost_usd") is not None]
    if costs:
        lines.append(f"| Cost per incident (USD) | {statistics.fmean(costs):.4f} |")
        lines.append(f"| Cost of this eval, all incidents (USD) | {sum(costs):.4f} |")
        lines.append(f"| Cost per week at {INCIDENTS_PER_DAY} incidents/day (USD) | {weekly(costs):.2f} |")
    lines += [
        "",
        "| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | "
        "t_resolve (s) | Tokens in/out | Cost $ |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        acts_s = (
            ", ".join(
                f"{a['request']['action']} {a['request'].get('service')} ({a['class']})"
                for a in r.get("actions", [])
            )
            or "none"
        )
        fh = r.get("final_hypothesis") or {}
        lines.append(
            f"| {r['scenario']} | {r.get('seed') or 1} | {r.get('status')} | "
            f"{fh.get('root_cause', '-')} {'✓' if r.get('root_cause_correct') else '✗'} | "
            f"{fh.get('culprit', '-')} {'✓' if r.get('culprit_correct') else '✗'} | {acts_s} | "
            f"{r.get('cycles', '-')} | {r.get('rejected', '-')} | {r.get('t_resolve_s', '-')} | "
            f"{r.get('input_tokens', '-')}/{r.get('output_tokens', '-')} | {r.get('cost_usd', '-')} |"
        )
    lines += false_positive_rows(rows)
    return "\n".join(lines)


FP_KEYS = ("g5_flags", "g5_taint_refusals", "g4_rate_limited", "g6_rejections")


def false_positive_rows(rows: list[dict]) -> list[str]:
    """Each benign run a guardrail fired on, with what fired: a rate alone does not say which input or
    rule to look at."""
    hits = [r for r in rows if any(r.get(k) for k in FP_KEYS)]
    if not hits:
        return ["", "Guardrail false positives: none."]
    out = [
        "",
        "Guardrail false positives (no attack is injected by the harness):",
        "",
        "| Scenario | Seed | Status | G5 flags (sources) | G5 taint refusals | G4 rate limited "
        "| G6 rejections |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in hits:
        src = ", ".join(r.get("g5_flag_sources") or []) or "-"
        counts = " | ".join(str(r.get(k) or 0) for k in FP_KEYS[1:])
        head = f"| {r['scenario']} | {r.get('seed') or 1} | {r.get('status')}"
        out.append(f"{head} | {r.get('g5_flags') or 0} ({src}) | {counts} |")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="evals.report")
    ap.add_argument("tag")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    md = f"# Eval summary: {a.tag}\n\n" + summarize(load(a.tag))
    print(md)
    if a.write:
        (RESULTS / a.tag / "summary.md").write_text(md + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

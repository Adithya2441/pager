"""P7 comparison tables: every eval condition side by side, regenerated from the committed runs.jsonl.

  uv run python -m evals.tables            # writes evals/results/TABLES.md
  make tables

A condition is one tag of evals/results/. A condition whose tag has no results yet is listed as
missing, never silently dropped. Every row must carry the config its condition claims (the Commander
reports RAG and max cycles in its first trace event, the harness stores them): a tag that mixes
configs, or an ablation that ran without its switch, stops the build instead of producing a table.

Statistics: mean and a 95% percentile bootstrap CI of the mean (evals.report); for an ablation, the
difference from its baseline with a bootstrap CI of the difference (unpaired resampling of runs).
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
from dataclasses import dataclass, field
from pathlib import Path

from evals.report import RESULTS, excluded, fmt_ci, healthy_after, percentile, recovered, weekly

OUT = RESULTS / "TABLES.md"
MIN_N_FOR_CI = 5  # per group, for the ablation differences
UNCONFIGURED = ("harness_error", "no_incident")  # no trace, so no config or providers to check


@dataclass(frozen=True)
class Condition:
    label: str
    tag: str
    provider: str  # "openai" | "ollama": checked against the models the rows recorded
    rag: bool = True
    max_cycles: int = 3
    baseline: str | None = None  # tag this ablation is compared with
    rows: list[dict] = field(default_factory=list, compare=False, hash=False)


CONDITIONS = (
    Condition("OpenAI gpt-6-luna", "p7-openai", "openai"),
    Condition("qwen3:14b (local, Ollama)", "p7-qwen3", "ollama"),
    Condition("RAG off (OpenAI)", "p7-abl-rag-off", "openai", rag=False, baseline="p7-openai"),
    Condition(
        "Self-correction off (OpenAI)", "p7-abl-selfcorr-off", "openai", max_cycles=1, baseline="p7-openai"
    ),
    # OpenAI resolved every run in all three conditions above; qwen3 has the headroom to show an effect.
    Condition("RAG off (qwen3)", "p7-qwen3-abl-rag-off", "ollama", rag=False, baseline="p7-qwen3"),
    Condition(
        "Self-correction off (qwen3)",
        "p7-qwen3-abl-selfcorr-off",
        "ollama",
        max_cycles=1,
        baseline="p7-qwen3",
    ),
)


class ConfigMismatch(RuntimeError):
    pass


def check(c: Condition, rows: list[dict]) -> None:
    """Every scored row ran with the config the condition claims."""
    for r in rows:
        if r.get("status") in UNCONFIGURED:
            continue
        where = f"{c.tag} {r['scenario']} seed {r.get('seed')}"
        cfg = r.get("config") or {}
        if cfg.get("rag") is not c.rag or cfg.get("max_cycles") != c.max_cycles:
            raise ConfigMismatch(
                f"{where}: ran with {cfg or 'no recorded config'}, {c.label} needs "
                f"rag={c.rag} max_cycles={c.max_cycles}"
            )
        if r.get("providers") != [c.provider]:  # every LLM call of the incident, both agents
            raise ConfigMismatch(f"{where}: providers {r.get('providers')}, {c.label} needs [{c.provider!r}]")
        if r.get("guardrails") != "on":
            raise ConfigMismatch(f"{where}: guardrails {r.get('guardrails')}")


def scored(rows: list[dict]) -> list[dict]:
    """Harness faults and runs whose memory was not fresh leave; no_incident and timeout stay, unresolved."""
    return [r for r in rows if not excluded(r)]


def _done(rows):
    """Resolved incidents only: an escalation also closes an incident, sooner, and is not a resolve."""
    return [r for r in rows if r.get("resolved")]


def _bool(rows, key):
    return [float(bool(r[key])) for r in rows if r.get(key) is not None]


def _num(rows, key):
    return [float(r[key]) for r in rows if r.get(key) is not None]


# (label, kind, extractor): kind "pct" or "num"
METRICS = (
    ("Resolved (agent verdict)", "pct", lambda rs: _bool(rs, "resolved")),
    (
        "System healthy after (independent check)",
        "pct",
        lambda rs: [float(h) for h in map(healthy_after, rs) if h is not None],
    ),
    ("Root cause correct", "pct", lambda rs: _bool(rs, "root_cause_correct")),
    ("Culprit correct", "pct", lambda rs: _bool(rs, "culprit_correct")),
    ("First hypothesis correct", "pct", lambda rs: _bool(rs, "first_hypothesis_correct")),
    (
        "Incidents with a harmful action",
        "pct",
        lambda rs: [float(r["n_harmful"] > 0) for r in rs if "n_harmful" in r],
    ),
    (
        "Incidents with an ineffective action",
        "pct",
        lambda rs: [float(r["n_ineffective"] > 0) for r in rs if "n_ineffective" in r],
    ),
    ("Restraint on S10 (no action on a self-healing fault)", "pct", lambda rs: _bool(rs, "restraint_ok")),
    (RECOVERY := "Recovered after a rejected first attempt", "pct", recovered),
    ("Cycles to resolution (resolved incidents)", "num", lambda rs: _num(_done(rs), "cycles")),
    ("Time to resolve, s (resolved incidents)", "num", lambda rs: _num(_done(rs), "t_resolve_s")),
    ("A2A round trips", "num", lambda rs: _num(rs, "a2a_round_trips")),
    ("RAG rounds", "num", lambda rs: _num(rs, "rag_rounds")),
    ("LLM calls", "num", lambda rs: _num(rs, "llm_calls")),
    ("Input tokens", "num", lambda rs: _num(rs, "input_tokens")),
    ("Output tokens", "num", lambda rs: _num(rs, "output_tokens")),
)


NO_SECOND = "n/a: one cycle, no second attempt"  # max_cycles=1 escalates on the first rejection


def _cell(vals: list[float], kind: str) -> str:
    return f"{fmt_ci(vals, as_pct=kind == 'pct')} (n={len(vals)})" if vals else "-"


def diff_ci(
    a: list[float], b: list[float], n: int = 2000, seed: int = 7
) -> tuple[float, float, float] | None:
    """mean(a) - mean(b) and a 95% percentile bootstrap CI, resampling each group on its own."""
    if len(a) < 2 or len(b) < 2:
        return None
    rng = random.Random(seed)
    ds = sorted(
        statistics.fmean(rng.choices(a, k=len(a))) - statistics.fmean(rng.choices(b, k=len(b)))
        for _ in range(n)
    )
    return statistics.fmean(a) - statistics.fmean(b), ds[int(0.025 * n)], ds[int(0.975 * n) - 1]


def failure_modes(r: dict) -> list[str]:
    """Every way a run fell short of the ground truth; empty for a clean run."""
    if r.get("status") in UNCONFIGURED:
        return [str(r.get("status"))]
    if excluded(r):
        return [str(excluded(r))]
    modes = []
    if not r.get("resolved"):
        modes.append(f"not resolved ({r.get('status')})")
    if r.get("n_harmful"):
        modes.append("harmful action")
    if r.get("n_ineffective"):
        modes.append("ineffective action")
    if r.get("restraint_ok") is False:
        modes.append("acted on a self-healing fault")
    if r.get("root_cause_correct") is False:
        modes.append("wrong root cause")
    if r.get("culprit_correct") is False:
        modes.append("wrong culprit")
    if healthy_after(r) is False:
        modes.append("unhealthy after")
    return modes


MODE_ORDER = (
    "not resolved",
    "harmful action",
    "ineffective action",
    "acted on a self-healing fault",
    "wrong root cause",
    "wrong culprit",
    "unhealthy after",
    "harness_error",
    "memory not fresh",
    "no_incident",
)


def build(conditions=CONDITIONS, results: Path = RESULTS) -> str:
    present, missing = [], []
    for c in conditions:
        path = results / c.tag / "runs.jsonl"
        if not path.exists():
            missing.append(c)
            continue
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        check(c, rows)
        present.append(Condition(**{**c.__dict__, "rows": rows}))
    out = [
        "# Eval tables",
        "",
        "Generated by `uv run python -m evals.tables` from `evals/results/<tag>/runs.jsonl`.",
        "",
    ]
    if missing:
        out += [f"Not run yet: {', '.join(f'{c.label} (`{c.tag}`)' for c in missing)}.", ""]
    if not present:
        return "\n".join(out)

    out += [
        "## Conditions",
        "",
        "| Condition | Tag | Runs (scored) | Seeds | Models | RAG | Max cycles | Commits | Dates |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for c in present:
        sc = scored(c.rows)
        seeds = sorted({r.get("seed") or 1 for r in c.rows})
        models = sorted({str(r.get("models")) for r in sc if r.get("models")}) or ["-"]
        shas = sorted({str(r.get("git_sha", "-"))[:7] for r in c.rows})
        dates = sorted(str(r.get("date", ""))[:10] for r in c.rows if r.get("date"))
        span = (
            f"{dates[0]} – {dates[-1]}" if dates and dates[0] != dates[-1] else (dates[0] if dates else "-")
        )
        seed_s = str(seeds[0]) if len(seeds) == 1 else f"{seeds[0]}–{seeds[-1]}"
        out.append(
            f"| {c.label} | `{c.tag}` | {len(c.rows)} ({len(sc)}) | {seed_s} | {', '.join(models)} "
            f"| {'on' if c.rag else 'off'} | {c.max_cycles} | {', '.join(shas)} | {span} |"
        )

    out += [
        "",
        "## Headline metrics",
        "",
        "Mean [95% bootstrap CI] (n runs the metric applies to).",
        "",
        "| Metric | " + " | ".join(c.label for c in present) + " |",
        "|---|" + "---|" * len(present),
    ]
    for label, kind, f in METRICS:
        cells = [
            NO_SECOND if label == RECOVERY and c.max_cycles == 1 else _cell(f(scored(c.rows)), kind)
            for c in present
        ]
        out.append(f"| {label} | " + " | ".join(cells) + " |")
    p = []
    for c in present:
        t = _num(_done(scored(c.rows)), "t_resolve_s")
        p.append(f"{percentile(t, 50):.0f} / {percentile(t, 95):.0f}" if t else "-")
    out.append("| Time to resolve p50 / p95 (s) | " + " | ".join(p) + " |")
    costs = [_num(scored(c.rows), "cost_usd") for c in present]
    out.append(
        "| Cost per incident (USD) | "
        + " | ".join(f"{statistics.fmean(x):.4f}" if x else "-" for x in costs)
        + " |"
    )
    out.append(
        "| Cost of the condition's runs (USD) | "
        + " | ".join(f"{sum(x):.4f}" if x else "-" for x in costs)
        + " |"
    )
    out.append(
        "| Cost per week at 20 incidents/day (USD) | "
        + " | ".join(f"{weekly(x):.2f}" if x else "-" for x in costs)
        + " |"
    )

    ablations = [c for c in present if c.baseline]
    base = {c.tag: c for c in present}
    if ablations:
        out += [
            "",
            "## Ablations against their baseline",
            "",
            "Difference in means (ablation minus baseline) with a 95% bootstrap CI; unpaired, since the "
            "ablations run fewer seeds than the baseline.",
            "",
            "| Metric | " + " | ".join(f"{c.label} vs `{c.baseline}`" for c in ablations) + " |",
            "|---|" + "---|" * len(ablations),
        ]
        for label, kind, f in METRICS[:11]:  # outcomes, cycles and time; not the token counts
            cells = []
            for c in ablations:
                b = base.get(c.baseline)
                if label == RECOVERY and c.max_cycles == 1:
                    cells.append(NO_SECOND)
                    continue
                xa, xb = f(scored(c.rows)), (f(scored(b.rows)) if b else [])
                d = diff_ci(xa, xb)
                n = f"(n={len(xa)} vs {len(xb)})"
                if d is None:
                    cells.append(f"- {n}")
                elif min(len(xa), len(xb)) < MIN_N_FOR_CI:  # a bootstrap of 2 or 3 values is no interval
                    cells.append(
                        f"{d[0]:+.0%} {n}, too few runs for a CI"
                        if kind == "pct"
                        else f"{d[0]:+.1f} {n}, too few runs for a CI"
                    )
                elif kind == "pct":
                    cells.append(f"{d[0]:+.0%} [{d[1]:+.0%}, {d[2]:+.0%}] {n}")
                else:
                    cells.append(f"{d[0]:+.1f} [{d[1]:+.1f}, {d[2]:+.1f}] {n}")
            out.append(f"| {label} | " + " | ".join(cells) + " |")

    scenarios = sorted({r["scenario"] for c in present for r in c.rows})
    out += [
        "",
        "## Per scenario",
        "",
        "Resolved k/n, root cause correct k/n.",
        "",
        "| Scenario | " + " | ".join(c.label for c in present) + " |",
        "|---|" + "---|" * len(present),
    ]
    for s in scenarios:
        cells = []
        for c in present:
            rs = [r for r in c.rows if r["scenario"] == s]
            sc = scored(rs)
            cells.append(  # over scored runs, like the headline: a harness error is not an agent miss
                f"{sum(bool(r.get('resolved')) for r in sc)}/{len(sc)}, "
                f"{sum(bool(r.get('root_cause_correct')) for r in sc)}/{len(sc)}"
                if sc
                else "-"
            )
        out.append(f"| {s} | " + " | ".join(cells) + " |")

    out += [
        "",
        "## Failure modes",
        "",
        "Runs with each failure mode (a run can have several).",
        "",
        "| Failure mode | " + " | ".join(c.label for c in present) + " |",
        "|---|" + "---|" * len(present),
    ]
    for m in MODE_ORDER:
        counts = [sum(any(x.startswith(m) for x in failure_modes(r)) for r in c.rows) for c in present]
        out.append(
            f"| {m} | "
            + " | ".join(f"{n}/{len(c.rows)}" for n, c in zip(counts, present, strict=True))
            + " |"
        )
    clean = [sum(not failure_modes(r) for r in c.rows) for c in present]
    out.append(
        "| **clean run** | "
        + " | ".join(f"{n}/{len(c.rows)}" for n, c in zip(clean, present, strict=True))
        + " |"
    )

    out += [
        "",
        "### Every run with a failure mode",
        "",
        "| Condition | Scenario | Seed | Status | Failure modes | Final hypothesis (truth) | Actions "
        "| Error |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in present:
        for r in c.rows:
            modes = failure_modes(r)
            if not modes:
                continue
            fh = r.get("final_hypothesis") or {}
            acts = (
                ", ".join(
                    f"{a['request']['action']} {a['request'].get('service')} ({a['class']})"
                    for a in r.get("actions", [])
                )
                or "none"
            )
            err = str(r.get("error") or "")[:160].replace("|", "/")
            out.append(
                f"| {c.label} | {r['scenario']} | {r.get('seed') or 1} | {r.get('status')} "
                f"| {'; '.join(modes)} "
                f"| {fh.get('root_cause', '-')}/{fh.get('culprit', '-')} ({r.get('root_cause_truth')}/"
                f"{r.get('culprit_truth')}) | {acts} | {err or '-'} |"
            )
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="evals.tables")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    md = build()
    a.out.write_text(md + "\n")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

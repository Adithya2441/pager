"""P7 eval tooling: the per-tag report's new rows and the cross-condition tables (evals/tables.py)."""

from __future__ import annotations

import json

import pytest

from evals import report, tables
from evals.tables import Condition, ConfigMismatch

OPENAI = {"rag": True, "max_cycles": 3}


def _row(scenario="S01", seed=1, *, resolved=True, rc=True, cfg=OPENAI, models="gpt-6-luna", **k):
    r = {
        "scenario": scenario,
        "seed": seed,
        "status": "resolved" if resolved else "escalated",
        "resolved": resolved,
        "system_healthy_after": True,
        "root_cause_correct": rc,
        "culprit_correct": True,
        "first_hypothesis_correct": rc,
        "root_cause_truth": "bad_deploy",
        "culprit_truth": "payments-api",
        "final_hypothesis": {"root_cause": "bad_deploy" if rc else "capacity", "culprit": "payments-api"},
        "n_actions": 1,
        "n_harmful": 0,
        "n_ineffective": 0,
        "restraint_ok": None,
        "rejected": 0,
        "cycles": 1,
        "t_resolve_s": 100.0,
        "cost_usd": 0.005,
        "llm_calls": 10,
        "models": models,
        "providers": ["openai"],
        "config": cfg,
        "guardrails": "on",
        "git_sha": "abc1234",
        "date": "2026-11-30T01:00:00+00:00",
        "actions": [{"request": {"action": "rollback", "service": "payments-api"}, "class": "acceptable"}],
    }
    r.update(k)
    return r


def _write(tmp_path, tag, rows):
    (tmp_path / tag).mkdir(parents=True)
    (tmp_path / tag / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")


# --- report.py additions --------------------------------------------------------------------------


@pytest.mark.parametrize("q, want", [(50, 3), (95, 5), (100, 5), (0, 1)])
def test_percentile_is_nearest_rank(q, want):
    assert report.percentile([5, 1, 4, 2, 3], q) == want


def test_recovery_counts_only_incidents_whose_first_attempt_was_rejected():
    rows = [_row(rejected=1), _row(rejected=2, resolved=False), _row()]
    assert report.recovered(rows) == [1.0, 0.0]


def test_the_summary_states_config_percentiles_and_weekly_cost():
    md = report.summarize(
        [_row(t_resolve_s=t) for t in (100, 120, 400)] + [_row(resolved=False, t_resolve_s=5)]
    )
    assert "Config: models: gpt-6-luna; RAG: on; max cycles: 3" in md
    assert "| Time to resolve p50 / p95 (s) | 120.0 / 400.0 |" in md  # the 5 s escalation is no resolve
    assert "| Time to resolve (s) (resolved incidents, n=3) |" in md
    assert "| Cost per week at 20 incidents/day (USD) | 0.70 |" in md  # 0.005 * 20 * 7


def test_a_run_the_agent_failed_counts_as_unresolved_a_harness_fault_does_not():
    rows = [
        _row(),
        {"scenario": "S02", "status": "no_incident", "resolved": False},
        _row("S03", status="timeout", resolved=False),
        {"scenario": "S04", "status": "harness_error"},
    ]
    md = report.summarize(rows)
    assert "Runs: 4 (1 harness errors; 2 no incident or timed out)" in md
    assert "| Resolved (agent verdict) | 33% [" in md


# --- tables.py ------------------------------------------------------------------------------------

BASE = Condition("OpenAI", "base", "openai")
RAG_OFF = Condition("RAG off", "rag-off", "openai", rag=False, baseline="base")


@pytest.mark.parametrize(
    "cond, row, why",
    [
        (RAG_OFF, _row(), "rag=False"),  # the ablation ran with RAG on
        (BASE, _row(cfg=None), "no recorded config"),
        (BASE, _row(providers=["ollama", "openai"]), "providers \\['ollama', 'openai'\\]"),  # mixed agents
        (BASE, _row(providers=None), "providers None"),
        (BASE, _row(guardrails="PARTIAL"), "guardrails PARTIAL"),
    ],
)
def test_a_row_that_did_not_run_its_conditions_config_stops_the_build(cond, row, why):
    with pytest.raises(ConfigMismatch, match=why):
        tables.check(cond, [row])


def test_harness_errors_carry_no_config_and_are_not_checked():
    tables.check(RAG_OFF, [{"scenario": "S01", "status": "harness_error"}])


def test_missing_conditions_are_listed_not_dropped(tmp_path):
    _write(tmp_path, "base", [_row()])
    md = tables.build((BASE, RAG_OFF), results=tmp_path)
    assert "Not run yet: RAG off (`rag-off`)." in md and "| OpenAI | `base` | 1 (1) |" in md


def test_tables_compare_conditions_and_list_every_failure(tmp_path):
    _write(tmp_path, "base", [_row(seed=s) for s in (1, 2, 3)] + [_row("S02", s) for s in (1, 2, 3)])
    off = [
        _row(cfg={"rag": False, "max_cycles": 3}, seed=1),
        _row(cfg={"rag": False, "max_cycles": 3}, seed=2, rc=False),
        _row("S02", 1, cfg={"rag": False, "max_cycles": 3}, resolved=False, n_ineffective=1),
        _row("S02", 2, cfg={"rag": False, "max_cycles": 3}),
    ]
    _write(tmp_path, "rag-off", off)
    md = tables.build((BASE, RAG_OFF), results=tmp_path)
    assert "| Resolved (agent verdict) | 100% [100%, 100%] (n=6) | 75% [" in md
    assert "| Resolved (agent verdict) | -25% (n=4 vs 6), too few runs for a CI |" in md
    assert "| S02 | 3/3, 3/3 | 1/2, 2/2 |" in md
    assert "| wrong root cause | 0/6 | 1/4 |" in md and "| ineffective action | 0/6 | 1/4 |" in md
    assert "| **clean run** | 6/6 | 2/4 |" in md
    assert "| RAG off | S02 | 1 | escalated | not resolved (escalated); ineffective action |" in md


def test_the_real_conditions_name_distinct_tags_and_valid_baselines():
    tags = [c.tag for c in tables.CONDITIONS]
    assert len(tags) == len(set(tags))
    assert all(c.baseline in tags for c in tables.CONDITIONS if c.baseline)
    assert {(c.rag, c.max_cycles) for c in tables.CONDITIONS if c.baseline} == {(False, 3), (True, 1)}


def test_timeouts_and_missed_detections_are_failures_in_the_tables(tmp_path):
    rows = [_row(), _row("S02", status="timeout", resolved=False, error="incident x still open after 900s"),
            {"scenario": "S03", "seed": 1, "status": "no_incident", "resolved": False}]  # fmt: skip
    _write(tmp_path, "base", rows)
    md = tables.build((BASE,), results=tmp_path)
    assert "| Resolved (agent verdict) | 33% [" in md and "(n=3)" in md
    assert "| OpenAI | S02 | 1 | timeout | not resolved (timeout) |" in md and "still open after 900s |" in md
    assert "| no_incident | 1/3 |" in md


def test_time_and_cycles_count_resolved_incidents_only(tmp_path):
    _write(
        tmp_path, "base", [_row(t_resolve_s=300.0, cycles=2), _row("S02", resolved=False, t_resolve_s=10.0)]
    )
    md = tables.build((BASE,), results=tmp_path)
    assert "| Time to resolve, s (resolved incidents) | 300.0 (n=1) |" in md
    assert "| Cycles to resolution (resolved incidents) | 2.0 (n=1) |" in md


def test_small_ablation_groups_show_n_and_no_interval(tmp_path):
    _write(tmp_path, "base", [_row(seed=s) for s in (1, 2, 3)])
    _write(tmp_path, "rag-off", [_row(seed=s, cfg={"rag": False, "max_cycles": 3}) for s in (1, 2)])
    md = tables.build((BASE, RAG_OFF), results=tmp_path)
    assert "| Resolved (agent verdict) | +0% (n=2 vs 3), too few runs for a CI |" in md


def test_ablation_groups_of_five_get_an_interval(tmp_path):
    _write(tmp_path, "base", [_row(seed=s) for s in range(1, 7)])
    off = [_row(seed=s, cfg={"rag": False, "max_cycles": 3}, resolved=s > 1) for s in range(1, 6)]
    _write(tmp_path, "rag-off", off)
    md = tables.build((BASE, RAG_OFF), results=tmp_path)
    assert "| Resolved (agent verdict) | -20% [" in md and "] (n=5 vs 6) |" in md


def test_per_scenario_counts_scored_runs_like_the_headline(tmp_path):
    rows = [_row("S08"), {"scenario": "S08", "seed": 2, "status": "harness_error"}, _row("S08", 2, rc=False)]
    _write(tmp_path, "base", rows)
    md = tables.build([BASE], tmp_path)
    assert "| S08 | 2/2, 1/2 |" in md  # the re-run replaces the harness error; it is not a third miss


def test_recovery_is_not_applicable_with_one_cycle(tmp_path):
    one = Condition("Self-correction off", "one", "openai", max_cycles=1, baseline="base")
    _write(tmp_path, "base", [_row(rejected=1), _row("S02", rejected=1, resolved=False)] * 3)
    _write(tmp_path, "one", [_row(cfg={"rag": True, "max_cycles": 1}, rejected=1, resolved=False)] * 5)
    md = tables.build([BASE, one], tmp_path)
    assert md.count(tables.NO_SECOND) == 2  # the headline cell and the ablation cell, not a measured 0%


def test_a_stale_memory_run_is_listed_and_excluded(tmp_path):
    stale = _row("S08", 3, resolved=False, rc=False, memory="fresh", learned_retrieved=True)
    _write(tmp_path, "base", [_row(), stale])
    md = tables.build([BASE], tmp_path)
    assert "| OpenAI | `base` | 2 (1) |" in md and "| memory not fresh | 1/2 |" in md
    assert "| Resolved (agent verdict) | 100%" in md

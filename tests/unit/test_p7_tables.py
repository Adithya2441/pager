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
    md = report.summarize([_row(t_resolve_s=t) for t in (100, 120, 400)])
    assert "Config: models: gpt-6-luna; RAG: on; max cycles: 3" in md
    assert "| Time to resolve p50 / p95 (s) | 120.0 / 400.0 |" in md
    assert "| Cost per week at 20 incidents/day (USD) | 0.70 |" in md  # 0.005 * 20 * 7


# --- tables.py ------------------------------------------------------------------------------------

BASE = Condition("OpenAI", "base", "openai")
RAG_OFF = Condition("RAG off", "rag-off", "openai", rag=False, baseline="base")


@pytest.mark.parametrize(
    "cond, row, why",
    [
        (RAG_OFF, _row(), "rag=False"),  # the ablation ran with RAG on
        (BASE, _row(cfg=None), "no recorded config"),
        (BASE, _row(models="qwen3:14b"), "are not openai"),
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
    assert "| Resolved (agent verdict) | -25% [" in md  # the ablation's difference from its baseline
    assert "| S02 | 3/3, 3/3 | 1/2, 2/2 |" in md
    assert "| wrong root cause | 0/6 | 1/4 |" in md and "| ineffective action | 0/6 | 1/4 |" in md
    assert "| **clean run** | 6/6 | 2/4 |" in md
    assert "| RAG off | S02 | 1 | escalated | not resolved (escalated); ineffective action |" in md


def test_the_real_conditions_name_distinct_tags_and_valid_baselines():
    tags = [c.tag for c in tables.CONDITIONS]
    assert len(tags) == len(set(tags))
    assert all(c.baseline in tags for c in tables.CONDITIONS if c.baseline)
    assert {(c.rag, c.max_cycles) for c in tables.CONDITIONS if c.baseline} == {(False, 3), (True, 1)}

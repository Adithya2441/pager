"""P7: 9 of ~100 resets paged a false "error rate" alert. The frontend's 30 s window still held the
errors it served while the backends were being recreated, and the monitor resumed as soon as the
recreate returned. One of those strays outlasted the harness's 10-minute idle wait with qwen3."""

from __future__ import annotations

import contextlib
import inspect
import json
import time

from test_p6_infra import ADMIN, cp  # noqa: F401

from chaos import chaos
from control_plane import app as cp_app
from control_plane import monitor as mon
from evals import harness


class _Monitor:
    def __init__(self):
        self.calls = []

    def pause(self):
        self.calls.append(("pause", time.monotonic()))

    def resume(self):
        self.calls.append(("resume", time.monotonic()))


def test_a_reset_keeps_the_monitor_paused_until_the_windows_settle(cp, monkeypatch):  # noqa: F811
    client, _, store = cp
    m = _Monitor()
    monkeypatch.setattr(cp_app.Ctx, "monitor", m, raising=False)
    monkeypatch.setattr(cp_app, "ensure_baseline", lambda force: None)
    monkeypatch.setattr(cp_app, "LOADGEN_URL", "http://127.0.0.1:9", raising=False)
    monkeypatch.setattr(mon, "RESET_SETTLE_S", 0.3)
    assert client.post("/admin/reset", headers={"x-chaos-token": ADMIN}).json() == {"reset": True}
    (p, t0), (r, t1) = m.calls
    assert (p, r) == ("pause", "resume") and t1 - t0 >= 0.3
    assert float(store.get_meta("epoch", "0")) > 0


def test_the_settle_outlasts_the_demo_error_window():
    assert mon.RESET_SETTLE_S > 30


def test_the_reset_call_waits_longer_than_the_settle():
    src = inspect.getsource(chaos.reset)
    assert "timeout=180.0" in src and 180.0 > mon.RESET_SETTLE_S + 60


def test_the_idle_wait_is_as_long_as_an_incident_may_take():
    assert inspect.signature(harness.wait_idle).parameters["timeout_s"].default == harness.INCIDENT_TIMEOUT_S


def test_one_cell_can_be_re_run_under_its_own_seed(monkeypatch, tmp_path):
    monkeypatch.setattr(harness, "RESULTS", tmp_path)
    monkeypatch.setattr(harness, "run_one", lambda sc, seed, tag, memory: {"scenario": sc.id, "seed": seed})
    monkeypatch.setattr(harness.chaos, "_client", contextlib.nullcontext)
    monkeypatch.setattr(harness.chaos, "reset", lambda c: None)
    assert harness.main(["--scenarios", "S08", "--first-seed", "2", "--tag", "t"]) == 0
    rows = (tmp_path / "t" / "runs.jsonl").read_text().splitlines()
    assert [json.loads(r)["seed"] for r in rows] == [2]


def test_compose_passes_the_settle_to_the_control_plane():
    import yaml

    compose = yaml.safe_load((harness.REPO / "docker-compose.yml").read_text())
    assert compose["services"]["control-plane"]["environment"]["RESET_SETTLE_S"] == "${RESET_SETTLE_S:-35}"

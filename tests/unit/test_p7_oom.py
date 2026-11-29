"""P7, S02 "watch first": a container OOM-killed and restarted at once by the on-failure policy starts
its new run with State.OOMKilled cleared, so the agent saw "healthy, no OOM" between kills and watched
instead of rolling back. The control plane now follows Docker's `oom` events and reports them."""

from __future__ import annotations

import httpx
import pytest
from test_commander_tools import fake_cp  # noqa: F401
from test_monitor import _metrics, _replica

from commander.tools import control_plane as t
from control_plane import monitor as mon
from control_plane.docker_ops import DockerOps
from control_plane.monitor import breaches, summarize

NOW = 10_000.0


def _monitor(ops=None) -> mon.Monitor:
    return mon.Monitor(store=None, ops=ops)


def _snap(**k):
    return summarize("orders-api", [_replica(**k)], [_metrics()], [{"status": "ok"}])


@pytest.mark.parametrize(
    "ago, killed, count",
    [(None, False, 0), (30, True, 1), (200, False, 1), (700, False, 0)],
)
def test_an_oom_event_is_reported_for_a_minute_and_counted_for_ten(ago, killed, count):
    m = _monitor()
    if ago is not None:
        m.record_oom("orders-api", NOW - ago)
    snap = m.with_ooms(_snap(), now=NOW)
    assert (snap["oom_killed"], snap["oom_kills_10m"]) == (killed, count)
    assert snap["last_oom_s_ago"] == (ago if count else None)
    assert ("container was OOM-killed" in breaches(snap)) is killed


def test_the_flag_docker_still_shows_is_kept():
    assert _monitor().with_ooms(_snap(oom=True), now=NOW)["oom_killed"] is True


def test_ooms_count_per_service():
    m = _monitor()
    m.record_oom("payments-api", NOW - 5)
    assert m.with_ooms(_snap(), now=NOW)["oom_kills_10m"] == 0


def test_a_reset_forgets_the_ooms_and_ignores_kills_while_paused():
    m = _monitor()
    m.record_oom("orders-api", NOW - 5)
    m.pause()
    m.record_oom("orders-api", NOW - 1)
    m.resume()
    assert m.with_ooms(_snap(), now=NOW)["oom_kills_10m"] == 0


class _Events:
    def __init__(self, events):
        self.events_seen = events

    def events(self, decode, filters):
        assert decode and filters == {"type": "container", "event": "oom", "label": "pager.service"}
        return iter(self.events_seen)


def _ev(labels, ts=123):
    return {"Action": "oom", "time": ts, "Actor": {"Attributes": {"name": "x", **labels}}}


def test_oom_events_come_only_from_demo_containers():
    ops = DockerOps(client=_Events(
        [
            _ev({"pager.demo": "true", "pager.service": "orders-api"}, 100),
            _ev({"pager.service": "pager-db"}),  # no demo label: never reported
            _ev({"pager.demo": "true"}),  # no service
        ]
    ))  # fmt: skip
    assert list(ops.oom_events()) == [("orders-api", 100.0)]


def test_the_watcher_reconnects_after_the_stream_drops(monkeypatch):
    calls = []

    class Ops:
        def oom_events(self):
            calls.append(1)
            if len(calls) == 1:
                raise ConnectionError("docker went away")
            yield "orders-api", NOW

    def sleep(_):
        if len(calls) >= 2:
            raise SystemExit  # end the endless loop once it has reconnected

    monkeypatch.setattr(mon.time, "sleep", sleep)
    m = _monitor(Ops())
    with pytest.raises(SystemExit):
        m.watch_ooms()
    assert len(calls) == 2 and m.ooms == {"orders-api": [NOW]}


def test_the_memory_limit_is_in_the_service_view():
    r = {**_replica(), "mem_limit_mb": 256}
    assert summarize("orders-api", [r], [_metrics()], [{"status": "ok"}])["mem_limit_mb"] == 256
    assert _snap()["mem_limit_mb"] is None


def test_the_commanders_metrics_tool_shows_the_oom_evidence(fake_cp):  # noqa: F811
    snap = {**_monitor().with_ooms(_snap(), now=NOW), "mem_limit_mb": 256}
    snap.update(oom_kills_10m=2, last_oom_s_ago=40, oom_killed=True)
    fake_cp["/services/orders-api/metrics"] = lambda r: httpx.Response(200, json=snap)
    out = t.get_service_metrics.invoke({"service": "orders-api"})
    for field in ('"oom_killed":true', '"oom_kills_10m":2', '"last_oom_s_ago":40', '"mem_limit_mb":256'):
        assert field in out


class _Container:
    def __init__(self, memory):
        self.name = "pager-orders-api-1"
        self.labels = {"pager.demo": "true", "pager.service": "orders-api", "pager.version": "v1"}
        self.attrs = {"State": {"Status": "running", "Running": True}, "RestartCount": 0,
                      "HostConfig": {"Memory": memory}}  # fmt: skip


class _List:
    def __init__(self, memory):
        self.containers = self
        self.memory = memory

    def list(self, all, filters):
        return [_Container(self.memory)]


@pytest.mark.parametrize("memory, mb", [(268435456, 256), (0, None)])
def test_docker_status_reports_the_memory_limit(memory, mb):
    assert DockerOps(client=_List(memory)).status("orders-api")[0]["mem_limit_mb"] == mb

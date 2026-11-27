from control_plane.monitor import breaches, degraded_now, summarize


def _replica(running=True, restarts=0, oom=False):
    return {"container": "c", "running": running, "restart_count": restarts, "oom_killed": oom}


def _metrics(requests=100, error_rate=0.0, p95=50.0, version="v1"):
    return {
        "requests": requests,
        "error_rate": error_rate,
        "latency_p95_ms": p95,
        "version": version,
        "rss_mb": 60,
    }


def test_healthy_service_has_no_breaches():
    snap = summarize("frontend", [_replica()], [_metrics()], [{"status": "ok", "checks": {}}])
    assert breaches(snap) == []


def test_error_rate_is_weighted_across_replicas():
    snap = summarize(
        "frontend",
        [_replica(), _replica()],
        [_metrics(100, 0.0), _metrics(100, 0.2)],
        [{"status": "ok"}, {"status": "ok"}],
    )
    assert snap["error_rate"] == 0.1
    assert any("error rate" in r for r in breaches(snap))


def test_low_traffic_does_not_page_on_error_rate():
    snap = summarize("frontend", [_replica()], [_metrics(5, 1.0)], [{"status": "ok"}])
    assert breaches(snap) == []


def test_down_restarting_slow_and_unhealthy():
    down = summarize("payments-api", [_replica(running=False)], [], [])
    assert "no running replicas" in breaches(down)

    looping = summarize("orders-api", [_replica(restarts=3, oom=True)], [_metrics()], [{"status": "ok"}])
    reasons = breaches(looping, restarted_recently=True)
    assert any("restarted" in r for r in reasons)
    assert "container was OOM-killed" in reasons

    slow = summarize("payments-api", [_replica()], [_metrics(p95=2600)], [{"status": "ok"}])
    assert any("p95" in r for r in breaches(slow))

    sick = summarize(
        "orders-api",
        [_replica()],
        [_metrics()],
        [{"status": "degraded", "checks": {"db": "error: too many clients"}}],
    )
    assert any("db=error: too many clients" in r for r in breaches(sick))


def test_unreachable_replica_counts_as_unhealthy():
    snap = summarize("frontend", [_replica()], [None], [None])
    assert snap["health"] == ["unreachable"]
    assert breaches(snap)


async def test_restart_keeps_service_in_breach_across_probes(tmp_path):
    """Crash loops must open an alert: one restart has to stay a breach for FIRE_AFTER probes."""
    from control_plane.monitor import Monitor
    from control_plane.state import Store

    store = Store(str(tmp_path / "cp.db"))
    m = Monitor(store, ops=None)
    healthy = summarize("orders-api", [_replica(restarts=0)], [_metrics()], [{"status": "ok"}])
    restarted = summarize("orders-api", [_replica(restarts=1)], [_metrics()], [{"status": "ok"}])
    await m._evaluate("orders-api", healthy)
    await m._evaluate("orders-api", restarted)
    await m._evaluate("orders-api", restarted)  # same count, but still within RESTART_BREACH_S
    assert [a["service"] for a in store.alerts(active_only=True)] == ["orders-api"]


async def test_pause_resolves_alerts_and_ignores_probes(tmp_path):
    from control_plane.monitor import Monitor
    from control_plane.state import Store

    store = Store(str(tmp_path / "cp.db"))
    m = Monitor(store, ops=None)
    down = summarize("payments-api", [_replica(running=False)], [], [])
    await m._evaluate("payments-api", down)
    await m._evaluate("payments-api", down)
    assert store.alerts(active_only=True)
    m.pause()
    assert store.alerts(active_only=True) == []
    await m.probe_all(client=None)  # paused: returns before touching docker or http
    assert m.latest == {}


def test_degraded_now_uses_the_short_window():
    """S10: the 30 s window still breaches while the last 10 s are already clean."""
    m = {**_metrics(100, 0.2, 2600), "requests_10s": 40, "error_rate_10s": 0.0, "latency_p95_10s_ms": 160.0}
    snap = summarize("payments-api", [_replica()], [m], [{"status": "ok"}])
    assert breaches(snap)
    assert degraded_now(snap) == []
    snap_bad = summarize("payments-api", [_replica()], [{**m, "error_rate_10s": 0.5}], [{"status": "ok"}])
    assert degraded_now(snap_bad)

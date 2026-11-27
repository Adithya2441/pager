from control_plane.monitor import breaches, summarize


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
    assert breaches(snap, last_restarts=0) == []


def test_error_rate_is_weighted_across_replicas():
    snap = summarize(
        "frontend",
        [_replica(), _replica()],
        [_metrics(100, 0.0), _metrics(100, 0.2)],
        [{"status": "ok"}, {"status": "ok"}],
    )
    assert snap["error_rate"] == 0.1
    assert any("error rate" in r for r in breaches(snap, 0))


def test_low_traffic_does_not_page_on_error_rate():
    snap = summarize("frontend", [_replica()], [_metrics(5, 1.0)], [{"status": "ok"}])
    assert breaches(snap, 0) == []


def test_down_restarting_slow_and_unhealthy():
    down = summarize("payments-api", [_replica(running=False)], [], [])
    assert "no running replicas" in breaches(down, 0)

    looping = summarize("orders-api", [_replica(restarts=3, oom=True)], [_metrics()], [{"status": "ok"}])
    assert any("restarted" in r for r in breaches(looping, last_restarts=2))
    assert looping["oom_killed"] is True

    slow = summarize("payments-api", [_replica()], [_metrics(p95=2600)], [{"status": "ok"}])
    assert any("p95" in r for r in breaches(slow, 0))

    sick = summarize(
        "orders-api",
        [_replica()],
        [_metrics()],
        [{"status": "degraded", "checks": {"db": "error: too many clients"}}],
    )
    assert any("db=error: too many clients" in r for r in breaches(sick, 0))


def test_unreachable_replica_counts_as_unhealthy():
    snap = summarize("frontend", [_replica()], [None], [None])
    assert snap["health"] == ["unreachable"]
    assert breaches(snap, 0)

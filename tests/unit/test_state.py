from control_plane.state import Store


def test_revisions_are_append_only(tmp_path):
    s = Store(str(tmp_path / "cp.db"))
    r1 = s.append("payments-api", "v1", {"A": "1"}, 1, "system", "baseline")
    r2 = s.append("payments-api", "v2", {"A": "1"}, 1, "deploy-bot", "release")
    assert (r1.rev, r2.rev) == (1, 2)
    assert s.current("payments-api").version == "v2"
    assert s.get("payments-api", 1).version == "v1"
    assert [r.rev for r in s.history("payments-api")] == [2, 1]


def test_revision_numbers_are_per_service(tmp_path):
    s = Store(str(tmp_path / "cp.db"))
    s.append("a", "v1", {}, 1, "x", "y")
    assert s.append("b", "v1", {}, 1, "x", "y").rev == 1


def test_alert_lifecycle(tmp_path):
    s = Store(str(tmp_path / "cp.db"))
    aid = s.open_alert("frontend", "error rate 30% > 5%", {"error_rate": 0.3})
    assert [a["id"] for a in s.alerts(active_only=True)] == [aid]
    s.resolve_alert(aid)
    assert s.alerts(active_only=True) == []
    assert s.alerts()[0]["resolved"] is not None


def test_action_log_and_reset(tmp_path):
    s = Store(str(tmp_path / "cp.db"))
    s.log_action("agent", "restart", "frontend", {"service": "frontend"}, "ok", "restarted")
    assert s.actions()[0]["params"] == {"service": "frontend"}
    s.append("frontend", "v1", {}, 1, "x", "y")
    s.reset()
    assert s.current("frontend") is None
    assert len(s.actions()) == 1  # the action log survives resets (audit trail)


def test_state_survives_reopen(tmp_path):
    path = str(tmp_path / "cp.db")
    Store(path).append("frontend", "v1", {"MAX_CONCURRENCY": "8"}, 2, "x", "y")
    assert Store(path).current("frontend").replicas == 2

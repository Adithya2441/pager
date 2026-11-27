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


def _deploy(s, version, cfg=None, actor="deploy-bot"):
    return s.append("payments-api", version, cfg or {"A": "1"}, 1, actor, "x")


def _rollback(s):
    target = s.rollback_target("payments-api")
    if target is None:
        return None
    new = s.next("payments-api", target.version, target.config, 1, "agent", f"rollback to {target.rev}")
    s.commit(new, supersedes_after=target.rev)
    return target


def test_second_rollback_does_not_redeploy_the_bad_version(tmp_path):
    s = Store(str(tmp_path / "cp.db"))
    _deploy(s, "v1")
    _deploy(s, "v2")  # bad
    assert _rollback(s).rev == 1
    assert s.current("payments-api").version == "v1"
    assert _rollback(s) is None  # nothing earlier that differs and was not undone


def test_rollback_after_an_intermediate_change_undoes_one_step_at_a_time(tmp_path):
    s = Store(str(tmp_path / "cp.db"))
    _deploy(s, "v1")
    _deploy(s, "v2")
    _deploy(s, "v2", {"A": "2"}, actor="agent")  # agent tried a config change first
    assert _rollback(s).rev == 2  # undo the config change
    assert _rollback(s).rev == 1  # then undo the bad deploy
    assert s.current("payments-api").version == "v1"


def test_next_does_not_record_until_commit(tmp_path):
    s = Store(str(tmp_path / "cp.db"))
    _deploy(s, "v1")
    pending = s.next("payments-api", "v2", {}, 1, "agent", "x")
    assert pending.rev == 2
    assert s.current("payments-api").rev == 1  # apply failed -> nothing recorded


def test_old_schema_gets_superseded_column(tmp_path):
    import sqlite3

    path = str(tmp_path / "old.db")
    db = sqlite3.connect(path)
    db.execute(
        "create table revisions (id integer primary key autoincrement, service text, rev integer, "
        "version text, config text, replicas integer, actor text, reason text, ts real)"
    )
    db.commit()
    db.close()
    Store(path).append("frontend", "v1", {}, 1, "x", "y")

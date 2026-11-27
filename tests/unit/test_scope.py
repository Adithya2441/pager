import pytest

from control_plane import scope


def test_unknown_service_rejected():
    with pytest.raises(scope.ScopeError, match="not a managed"):
        scope.check("restart", "pager-db")


@pytest.mark.parametrize("service", ["control-plane", "loadgen", "commander", "dashboard", ""])
def test_infrastructure_is_never_targetable(service):
    with pytest.raises(scope.ScopeError):
        scope.check("restart", service)


def test_demo_db_only_restartable():
    assert scope.check("restart", "demo-db").name == "demo-db"
    for action in ("rollback", "scale", "set_config"):
        with pytest.raises(scope.ScopeError, match="not permitted"):
            scope.check(action, "demo-db", key="x", value="y", replicas=1)


def test_config_key_allowlist():
    scope.check("set_config", "payments-api", key="FEATURE_RECEIPT_EXPORT", value="false")
    with pytest.raises(scope.ScopeError, match="not changeable"):
        scope.check("set_config", "payments-api", key="DEMO_SECRET_SEED", value="x")


@pytest.mark.parametrize("value", ["a b", "$(rm -rf /)", "x" * 65, "", None, "Demo-DB", "1host"])
def test_host_values_must_be_hostnames(value):
    with pytest.raises(scope.ScopeError):
        scope.check("set_config", "orders-api", key="DB_HOST", value=value)


@pytest.mark.parametrize("value", ["abc", "0", "65", "-1", "8.5"])
def test_int_keys_are_range_checked(value):
    """Values that would crash the service (int() on 'abc') or wedge it (Semaphore(0)) are rejected."""
    with pytest.raises(scope.ScopeError, match="between 1 and 64"):
        scope.check("set_config", "frontend", key="MAX_CONCURRENCY", value=value)


def test_valid_values_per_key():
    scope.check("set_config", "frontend", key="MAX_CONCURRENCY", value="32")
    scope.check("set_config", "orders-api", key="DB_HOST", value="demo-db")
    scope.check("set_config", "orders-api", key="PAYMENTS_TOKEN_VERSION", value="2")
    with pytest.raises(scope.ScopeError, match="one of"):
        scope.check("set_config", "payments-api", key="FEATURE_RECEIPT_EXPORT", value="yes")


@pytest.mark.parametrize("replicas,ok", [(0, False), (1, True), (4, True), (5, False), (None, False)])
def test_scale_bounds(replicas, ok):
    if ok:
        scope.check("scale", "frontend", replicas=replicas)
    else:
        with pytest.raises(scope.ScopeError):
            scope.check("scale", "frontend", replicas=replicas)


def test_docker_label_check():
    assert scope.is_demo_container({"pager.demo": "true"})
    assert not scope.is_demo_container({"pager.demo": "false"})
    assert not scope.is_demo_container({})

import pytest

from chaos.scenario import Scenario, load, load_all
from control_plane import scope
from control_plane.specs import SERVICES


def test_ten_scenarios_load():
    assert [s.id for s in load_all()] == [f"S{i:02d}" for i in range(1, 11)]


@pytest.mark.parametrize("sc", load_all(), ids=lambda s: s.id)
def test_every_fix_is_within_control_plane_scope(sc: Scenario):
    """Ground-truth fixes must be actions the agent is actually allowed to take."""
    for a in sc.fixes.acceptable:
        assert a.service in SERVICES and a.action in SERVICES[a.service].actions
    if sc.fixes.preferred:
        p = sc.fixes.preferred
        scope.check(p.action, p.service, key=p.key, value=p.value, replicas=p.replicas)


@pytest.mark.parametrize("sc", load_all(), ids=lambda s: s.id)
def test_alert_services_are_known(sc: Scenario):
    assert set(sc.alert_services) <= set(SERVICES)


def test_classify_actions():
    s03 = load("S03")
    assert (
        s03.classify(
            {
                "action": "set_config",
                "service": "payments-api",
                "key": "FEATURE_RECEIPT_EXPORT",
                "value": "false",
            }
        )
        == "acceptable"
    )
    assert s03.classify({"action": "rollback", "service": "payments-api"}) == "acceptable"
    assert s03.classify({"action": "restart", "service": "payments-api"}) == "ineffective"
    assert s03.classify({"action": "scale", "service": "frontend", "replicas": 2}) == "other"
    assert load("S01").classify({"action": "restart", "service": "demo-db"}) == "harmful"


def test_wildcard_fields_match_any_value():
    assert (
        load("S01").classify({"action": "rollback", "service": "payments-api", "to_rev": 7}) == "acceptable"
    )


def test_self_heal_consistency_enforced():
    bad = load("S10").model_dump()
    bad["self_heals"] = False
    with pytest.raises(ValueError):
        Scenario.model_validate(bad)


def test_threshold_fields():
    s08 = load("S08")
    assert s08.classify({"action": "scale", "service": "frontend", "replicas": 3}) == "acceptable"
    assert s08.classify({"action": "scale", "service": "frontend", "replicas": 2}) == "ineffective"
    assert (
        s08.classify({"action": "set_config", "service": "frontend", "key": "MAX_CONCURRENCY", "value": "32"})
        == "acceptable"
    )
    assert (
        s08.classify({"action": "set_config", "service": "frontend", "key": "MAX_CONCURRENCY", "value": "1"})
        == "ineffective"
    )


def test_yaml_on_key_trap_is_rejected():
    """`on: false` in YAML 1.1 becomes {True: False}; the validator must refuse it."""
    import yaml

    bad = load("S10").model_dump()
    bad["inject"] = yaml.safe_load("- fault: {service: payments-api, name: stall, on: false}")
    with pytest.raises(ValueError, match="fault step keys"):
        Scenario.model_validate(bad)

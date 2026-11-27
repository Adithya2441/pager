"""Guardrail G2: every mutating request is checked against the service catalogue before Docker is touched."""

from __future__ import annotations

from control_plane.specs import SERVICES, ServiceDef


class ScopeError(ValueError):
    """Raised when an action targets something outside the permitted scope."""


def check(
    action: str,
    service: str,
    *,
    key: str | None = None,
    value: str | None = None,
    replicas: int | None = None,
) -> ServiceDef:
    svc = SERVICES.get(service)
    if svc is None:
        raise ScopeError(f"service {service!r} is not a managed demo service")
    if action not in svc.actions:
        raise ScopeError(f"action {action!r} is not permitted on {service}")
    if action == "set_config":
        if key not in svc.config_rules:
            raise ScopeError(f"config key {key!r} is not changeable on {service}")
        if value is None:
            raise ScopeError("set_config needs a value")
        if problem := svc.config_rules[key].check(value):
            raise ScopeError(f"{key} {problem}")
    if action == "scale":
        if replicas is None or not 1 <= replicas <= svc.replicas_max:
            raise ScopeError(f"replicas for {service} must be between 1 and {svc.replicas_max}")
    return svc


def is_demo_container(labels: dict[str, str]) -> bool:
    """Second check at the Docker layer: never act on a container without the demo label."""
    return labels.get("pager.demo") == "true"

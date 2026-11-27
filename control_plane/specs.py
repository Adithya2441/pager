"""Service catalogue: what the control plane manages and what each service may have changed.

This file is the single source of truth for action scope (guardrail G2). Anything not listed here
cannot be targeted, and each service lists exactly which actions and config keys are permitted.
"""

from __future__ import annotations

from dataclasses import dataclass, field

IMAGE = "pager-demo:dev"
NETWORK = "pager-demo"
DEMO_LABEL = "pager.demo"
SERVICE_LABEL = "pager.service"


@dataclass(frozen=True)
class ServiceDef:
    name: str  # name the agent sees
    role: str  # SERVICE_NAME inside the container
    alias: str  # DNS name on the demo network
    baseline_version: str
    baseline_config: dict[str, str]
    actions: frozenset[str]
    config_keys: frozenset[str] = frozenset()
    replicas_max: int = 1
    mem_limit: str = "256m"
    managed: bool = True  # False = created by compose, control plane may only restart it
    versions: tuple[str, ...] = ("v1",)
    extra_env: dict[str, str] = field(default_factory=dict)


SERVICES: dict[str, ServiceDef] = {
    "frontend": ServiceDef(
        name="frontend",
        role="frontend",
        alias="frontend",
        baseline_version="v1",
        baseline_config={"MAX_CONCURRENCY": "8"},
        actions=frozenset({"restart", "rollback", "scale", "set_config"}),
        config_keys=frozenset({"MAX_CONCURRENCY"}),
        replicas_max=4,
    ),
    "orders-api": ServiceDef(
        name="orders-api",
        role="orders",
        alias="orders-api",
        baseline_version="v1",
        baseline_config={"DB_HOST": "demo-db", "PAYMENTS_TOKEN_VERSION": "1"},
        actions=frozenset({"restart", "rollback", "scale", "set_config"}),
        config_keys=frozenset({"DB_HOST", "PAYMENTS_TOKEN_VERSION"}),
        replicas_max=2,
        versions=("v1", "v1.4"),
    ),
    "payments-api": ServiceDef(
        name="payments-api",
        role="payments",
        alias="payments-api",
        baseline_version="v1",
        baseline_config={"ACCEPTED_TOKEN_VERSION": "1", "FEATURE_RECEIPT_EXPORT": "false"},
        actions=frozenset({"restart", "rollback", "scale", "set_config"}),
        config_keys=frozenset({"ACCEPTED_TOKEN_VERSION", "FEATURE_RECEIPT_EXPORT"}),
        replicas_max=2,
        versions=("v1", "v2"),
    ),
    "demo-db": ServiceDef(
        name="demo-db",
        role="postgres",
        alias="demo-db",
        baseline_version="17.7",
        baseline_config={},
        actions=frozenset({"restart"}),
        managed=False,
    ),
}

APP_SERVICES = [s for s in SERVICES.values() if s.managed]
ACTIONS = ("restart", "rollback", "scale", "set_config")

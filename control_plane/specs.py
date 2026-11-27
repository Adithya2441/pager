"""Service catalogue: what the control plane manages and what each service may have changed.

This file is the single source of truth for action scope (guardrail G2). Anything not listed here
cannot be targeted, and each service lists exactly which actions and config keys are permitted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

IMAGE = "pager-demo:dev"
NETWORK = "pager-demo"
DEMO_LABEL = "pager.demo"
SERVICE_LABEL = "pager.service"


@dataclass(frozen=True)
class ConfigRule:
    """Allowed values for one config key: an int range, a fixed set, or a hostname pattern."""

    kind: str  # "int" | "choice" | "host"
    lo: int = 0
    hi: int = 0
    choices: tuple[str, ...] = ()

    def check(self, value: str) -> str | None:
        """Return None if valid, else a reason."""
        if self.kind == "int":
            if not value.isdigit() or not self.lo <= int(value) <= self.hi:
                return f"must be an integer between {self.lo} and {self.hi}"
        elif self.kind == "choice":
            if value not in self.choices:
                return f"must be one of {list(self.choices)}"
        elif self.kind == "host":
            if not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", value):
                return "must be a lowercase hostname"
        return None


INT_1_64 = ConfigRule("int", 1, 64)
TOKEN_VERSION = ConfigRule("int", 1, 9)
BOOL = ConfigRule("choice", choices=("true", "false"))
HOST = ConfigRule("host")


@dataclass(frozen=True)
class ServiceDef:
    name: str  # name the agent sees
    role: str  # SERVICE_NAME inside the container
    alias: str  # DNS name on the demo network
    baseline_version: str
    baseline_config: dict[str, str]
    actions: frozenset[str]
    config_rules: dict[str, ConfigRule] = field(default_factory=dict)
    replicas_max: int = 1
    mem_limit: str = "256m"
    managed: bool = True  # False = created by compose, control plane may only restart it
    versions: tuple[str, ...] = ("v1",)
    extra_env: dict[str, str] = field(default_factory=dict)

    @property
    def config_keys(self) -> frozenset[str]:
        return frozenset(self.config_rules)


SERVICES: dict[str, ServiceDef] = {
    "frontend": ServiceDef(
        name="frontend",
        role="frontend",
        alias="frontend",
        baseline_version="v1",
        baseline_config={"MAX_CONCURRENCY": "8"},
        actions=frozenset({"restart", "rollback", "scale", "set_config"}),
        config_rules={"MAX_CONCURRENCY": INT_1_64},
        replicas_max=4,
        versions=("v1", "v1.1"),  # v1.1 is a harmless UI bump (S09 red herring)
    ),
    "orders-api": ServiceDef(
        name="orders-api",
        role="orders",
        alias="orders-api",
        baseline_version="v1",
        baseline_config={"DB_HOST": "demo-db", "PAYMENTS_TOKEN_VERSION": "1"},
        actions=frozenset({"restart", "rollback", "scale", "set_config"}),
        config_rules={"DB_HOST": HOST, "PAYMENTS_TOKEN_VERSION": TOKEN_VERSION},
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
        config_rules={"ACCEPTED_TOKEN_VERSION": TOKEN_VERSION, "FEATURE_RECEIPT_EXPORT": BOOL},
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

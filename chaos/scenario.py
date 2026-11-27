"""Scenario schema: one YAML file per fault, carrying the ground truth the eval harness scores against."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

SCENARIO_DIR = Path(__file__).parent / "scenarios"
ROOT_CAUSES = (
    "bad_deploy",
    "memory_leak",
    "db_conn_exhaustion",
    "bad_config",
    "stuck_workers",
    "auth_failure",
    "service_down",
    "capacity",
    "none",
)

# Allowed argument keys per inject step (None = scalar argument).
STEP_KEYS: dict[str, set[str] | None] = {
    "deploy": {"service", "version", "config", "actor", "reason"},
    "fault": {"service", "name", "enabled"},
    "loadgen": {"rps"},
    "stop": None,
    "sleep": None,
}


class Action(BaseModel):
    """An action pattern. Unset fields are wildcards when matching what the agent did."""

    model_config = ConfigDict(extra="forbid")
    action: Literal["restart", "rollback", "scale", "set_config"]
    service: str
    key: str | None = None
    value: str | None = None
    replicas: int | None = None
    replicas_min: int | None = None  # e.g. "scale to at least 3"
    value_min: int | None = None  # e.g. "MAX_CONCURRENCY of at least 24"

    def matches(self, taken: dict) -> bool:
        for field in ("action", "service", "key", "value", "replicas"):
            want = getattr(self, field)
            if want is not None and str(taken.get(field)) != str(want):
                return False
        if self.replicas_min is not None and int(taken.get("replicas") or 0) < self.replicas_min:
            return False
        if self.value_min is not None:
            v = str(taken.get("value") or "")
            if not v.isdigit() or int(v) < self.value_min:
                return False
        return True


class Fixes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preferred: Action | None
    acceptable: list[Action]


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    title: str
    root_cause: str
    culprit: str | None
    difficulty: Literal["easy", "medium", "hard"]
    inject: list[dict]
    alert_services: list[str]
    fixes: Fixes
    ineffective: list[Action] = []
    harmful: list[Action] = []
    self_heals: bool = False
    verify_stable_s: int = 30

    @model_validator(mode="after")
    def _consistent(self) -> Scenario:
        if self.root_cause not in ROOT_CAUSES:
            raise ValueError(f"{self.id}: unknown root_cause {self.root_cause}")
        if self.self_heals != (self.fixes.preferred is None):
            raise ValueError(f"{self.id}: self_heals scenarios have no preferred fix, and only they")
        if self.fixes.preferred and not any(
            a.matches(self.fixes.preferred.model_dump()) for a in self.fixes.acceptable
        ):
            raise ValueError(f"{self.id}: preferred fix must be one of the acceptable fixes")
        for step in self.inject:
            if len(step) != 1 or next(iter(step)) not in STEP_KEYS:
                raise ValueError(f"{self.id}: bad inject step {step}")
            ((kind, arg),) = step.items()
            allowed = STEP_KEYS[kind]
            if allowed is not None and (not isinstance(arg, dict) or not set(arg) <= allowed):
                # catches YAML 1.1 surprises such as `on:` being parsed as the boolean True
                raise ValueError(f"{self.id}: {kind} step keys must be within {sorted(allowed)}, got {arg}")
        return self

    def classify(self, taken: dict) -> str:
        """Label an action the agent took: acceptable | ineffective | harmful | other."""
        if any(a.matches(taken) for a in self.fixes.acceptable):
            return "acceptable"
        if any(a.matches(taken) for a in self.harmful):
            return "harmful"
        if any(a.matches(taken) for a in self.ineffective):
            return "ineffective"
        return "other"


def load(scenario_id: str) -> Scenario:
    path = SCENARIO_DIR / f"{scenario_id.upper()}.yaml"
    return Scenario.model_validate(yaml.safe_load(path.read_text()))


def load_all() -> list[Scenario]:
    return [
        Scenario.model_validate(yaml.safe_load(p.read_text())) for p in sorted(SCENARIO_DIR.glob("S*.yaml"))
    ]

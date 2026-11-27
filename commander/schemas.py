"""Typed LLM outputs. Every decision the Commander makes is parsed into one of these, never free text."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from common.taxonomy import ROOT_CAUSES

RootCause = Literal[ROOT_CAUSES]  # type: ignore[valid-type]
ServiceName = Literal["frontend", "orders-api", "payments-api", "demo-db"]


class Plan(BaseModel):
    """Investigation plan for this cycle."""

    summary: str = Field(description="One sentence: what seems to be happening.")
    steps: list[str] = Field(description="2-5 concrete investigation steps, in order.", max_length=5)
    expected_observation: str = Field(description="What we expect to see if the leading suspicion is right.")


class Evidence(BaseModel):
    source: str = Field(
        description="Tool and target the fact came from, e.g. get_deploy_history(payments-api)."
    )
    fact: str = Field(description="The observed fact, quoted or paraphrased closely.")


class Hypothesis(BaseModel):
    root_cause: RootCause
    culprit: ServiceName | None = Field(
        description="Service whose change or state causes the incident; null for none."
    )
    explanation: str = Field(description="Causal chain from culprit to the observed symptoms.")
    evidence: list[Evidence] = Field(min_length=1, max_length=8)
    confidence: float = Field(ge=0, le=1)


class ProposedAction(BaseModel):
    """The single remediation step to take next, or no action."""

    action: Literal["restart", "rollback", "scale", "set_config", "none"]
    service: ServiceName | None = None
    key: str | None = Field(default=None, description="set_config only: the config key.")
    value: str | None = Field(default=None, description="set_config only: the new value.")
    replicas: int | None = Field(default=None, description="scale only: target replica count.")
    rationale: str = Field(description="Why this action addresses the hypothesized root cause.")
    expected_effect: str = Field(description="What should change in SLOs once it is applied.")
    risk: Literal["low", "medium", "high"]

    def as_request(self) -> dict:
        return {
            k: v
            for k, v in self.model_dump(include={"action", "service", "key", "value", "replicas"}).items()
            if v is not None
        }

    def signature(self) -> str:
        r = self.as_request()
        return f"{r.get('action')}:{r.get('service')}:{r.get('key')}={r.get('value')}:{r.get('replicas')}"


class Reflection(BaseModel):
    """After a failed verification: which part of the last attempt was wrong."""

    rejected_part: Literal["hypothesis", "action"] = Field(
        description="hypothesis = the diagnosis is disproven by the evidence; "
        "action = the diagnosis may still hold but this action did not fix it."
    )
    evidence: str = Field(description="What the verification showed that rules it out.")
    next_focus: str = Field(description="What to investigate next.")


class Postmortem(BaseModel):
    title: str
    summary: str = Field(description="2-3 sentences: impact, cause, fix.")
    timeline: list[str] = Field(description="Key events in order.")
    root_cause: RootCause
    culprit: ServiceName | None
    resolution: str
    what_went_wrong_in_the_response: str = Field(description="Rejected hypotheses or wasted actions, if any.")
    follow_ups: list[str] = Field(max_length=5)

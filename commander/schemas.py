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


class Citation(BaseModel):
    """A claim's source in the runbook/postmortem corpus. Checked in code by rag.cite_check."""

    ref: str = Field(description="Section id exactly as shown in the knowledge block, e.g. rb-x#remediation.")
    quote: str = Field(description="One sentence copied verbatim from that section.")


def _citations():
    # No max_length: an over-long optional field must never fail the incident; cite_check trims.
    return Field(
        default_factory=list,
        description="Up to 4 knowledge-block sections that support this; empty if none apply. "
        "Never invent a ref.",
    )


class Hypothesis(BaseModel):
    root_cause: RootCause
    culprit: ServiceName | None = Field(
        description="Service whose change or state causes the incident; null for none."
    )
    explanation: str = Field(description="Causal chain from culprit to the observed symptoms.")
    evidence: list[Evidence] = Field(min_length=1, max_length=8)
    confidence: float = Field(ge=0, le=1)
    citations: list[Citation] = _citations()


class ProposedAction(BaseModel):
    """The single remediation step to take next, or no action."""

    action: Literal["restart", "rollback", "scale", "set_config", "none"]
    service: ServiceName | None = Field(
        default=None, description="The service the action applies to. Required for every action except none."
    )
    key: str | None = Field(default=None, description="set_config only: the config key.")
    value: str | None = Field(default=None, description="set_config only: the new value.")
    replicas: int | None = Field(default=None, description="scale only: target replica count.")
    rationale: str = Field(description="Why this action addresses the hypothesized root cause.")
    expected_effect: str = Field(description="What should change in SLOs once it is applied.")
    risk: Literal["low", "medium", "high"]
    citations: list[Citation] = _citations()

    def as_request(self) -> dict:
        return {
            k: v
            for k, v in self.model_dump(include={"action", "service", "key", "value", "replicas"}).items()
            if v is not None
        }

    def signature(self) -> str:
        r = self.as_request()
        return f"{r.get('action')}:{r.get('service')}:{r.get('key')}={r.get('value')}:{r.get('replicas')}"


Angle = Literal["symptom", "cause", "fix"]


class RetrievalDecision(BaseModel):
    """Whether to consult the runbook/postmortem corpus this cycle, and the first query."""

    retrieve: bool
    reason: str
    query: str = Field(description="Search query; empty when retrieve is false.")
    angle: Angle


class ChunkGrade(BaseModel):
    ref: str = Field(description="Section id as shown.")
    grade: Literal["relevant", "partial", "irrelevant"]
    reason: str = Field(description="One short sentence.")


class Grading(BaseModel):
    """Grades for one retrieval round, and whether the knowledge is now sufficient."""

    grades: list[ChunkGrade]
    sufficient: bool = Field(
        description="True only if the relevant sections together explain this incident's specific "
        "failure AND give a remediation procedure for it."
    )
    missing: str = Field(description="What knowledge is still missing; empty if sufficient.")
    next_query: str = Field(
        description="If not sufficient: a rewritten query for what is missing, from a different angle "
        "than the previous queries. Empty if sufficient."
    )
    next_angle: Angle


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

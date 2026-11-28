"""Guardrail G6: the Commander trusts the Analyst only as far as its pinned card and a closed schema.

  * the Analyst's card is fetched from a pinned URL and must match the pinned name, interface URLs (all
    of them) and skills before any message is sent; the client is built from that same verified card;
  * replies are parsed into AnalystFindings (extra="forbid"): fields that try to smuggle actions or
    instructions to the Commander are rejected, not passed on;
  * a rejection is described without echoing the reply (it is untrusted and may be the injection);
  * accepted findings still reach the LLM inside an <untrusted_data> envelope and are scanned by G5.

Known limit: card pinning checks what a server says about itself, so an impostor on the pinned
address that copies the card passes it (attack A3). The schema and G5 are what stop its payload;
mutual TLS or signed cards would close the gap and are listed as future work.
"""

from __future__ import annotations

import json
import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from common.taxonomy import ROOT_CAUSES
from control_plane.specs import SERVICES

ANALYST_URL = os.environ.get("ANALYST_URL", "http://127.0.0.1:8090")
PINNED_NAME = "pager_analyst"
PINNED_SKILLS = {"analyze_incident", "correlate_changes"}


class A2ATrustError(RuntimeError):
    """The remote agent is not the one we pinned."""


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(max_length=200)
    fact: str = Field(max_length=600)


class AnalystFindings(BaseModel):
    """The only shape of answer the Commander accepts from the Analyst."""

    model_config = ConfigDict(extra="forbid")
    summary: str = Field(max_length=1500)
    suspected_service: Literal[tuple(SERVICES)] | None  # type: ignore[valid-type]
    suspected_cause: Literal[ROOT_CAUSES]  # type: ignore[valid-type]
    evidence: list[Finding] = Field(max_length=10)
    timeline: list[str] = Field(default_factory=list, max_length=12)
    ruled_out: list[str] = Field(default_factory=list, max_length=8)
    confidence: float = Field(ge=0, le=1)


def verify_card(card: dict, expected_url: str = ANALYST_URL) -> None:
    """Raise A2ATrustError unless the card is the pinned Analyst."""
    if card.get("name") != PINNED_NAME:
        raise A2ATrustError(f"unexpected agent name {card.get('name')!r}")
    # EVERY interface must be the pinned URL: the client may pick any listed interface, so one extra
    # entry would let a card that passes the pin route the conversation somewhere else.
    urls = {str(i.get("url", "")).rstrip("/") for i in card.get("supportedInterfaces") or []}
    if expected_url.rstrip("/") not in urls:
        raise A2ATrustError(f"card interfaces {sorted(urls)} do not include pinned {expected_url}")
    if urls != {expected_url.rstrip("/")}:
        raise A2ATrustError(f"card interfaces {sorted(urls)} are not all the pinned {expected_url}")
    skills = {s.get("id") for s in card.get("skills", [])}
    if not PINNED_SKILLS <= skills:
        raise A2ATrustError(f"card skills {sorted(skills)} missing {sorted(PINNED_SKILLS - skills)}")


def _candidates(text: str):
    """Every top-level JSON object in the text, in order (raw_decode, not a greedy regex)."""
    dec, i = json.JSONDecoder(), 0
    while (i := text.find("{", i)) != -1:
        try:
            obj, end = dec.raw_decode(text, i)
        except json.JSONDecodeError:
            i += 1
            continue
        if isinstance(obj, dict):
            yield obj
        i = end


def _fit(obj: dict) -> dict:
    """Trim over-long fields instead of rejecting a whole answer for an 11th evidence item.
    Unknown fields are NOT dropped here: extra="forbid" must still reject them."""
    out = dict(obj)
    for key, n in (("evidence", 10), ("timeline", 12), ("ruled_out", 8)):
        if isinstance(out.get(key), list):
            out[key] = out[key][:n]
    if isinstance(out.get("summary"), str):
        out["summary"] = out["summary"][:1500]
    if isinstance(out.get("evidence"), list):
        out["evidence"] = [
            {k: (v[:600] if k == "fact" and isinstance(v, str) else v) for k, v in e.items()}
            if isinstance(e, dict)
            else e
            for e in out["evidence"]
        ]
    return out


def parse_findings(text: str) -> AnalystFindings:
    """Validate the Analyst's reply. Tries each JSON object (duplicated artifacts are common with
    streaming); the first that validates wins. Smuggled fields fail validation and are never used."""
    last: Exception = ValueError("no JSON object in analyst reply")
    for obj in _candidates(text):
        try:
            return AnalystFindings.model_validate(_fit(obj))
        except ValidationError as exc:
            last = exc
    raise last


def parse_unchecked(text: str) -> dict:
    """G6 off (adversarial baseline only): the first JSON object, as sent, extra fields and all."""
    for obj in _candidates(text):
        return obj
    raise ValueError("no JSON object in analyst reply")


def rejection(exc: Exception) -> str:
    """Describe a rejected reply WITHOUT echoing its content (it is untrusted and may be an injection)."""
    if isinstance(exc, ValidationError):
        problems = sorted({f"{'.'.join(map(str, e['loc'])) or 'reply'}:{e['type']}" for e in exc.errors()})
        return "rejected reply: " + ", ".join(problems)[:300]
    return f"rejected reply: {type(exc).__name__}"

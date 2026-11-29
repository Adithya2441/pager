"""Long-term memory: a resolved incident's postmortem becomes a corpus document later incidents retrieve.

Only incidents whose recovery was verified objectively (status resolved / self_resolved) are written
back, so an unverified diagnosis never becomes "knowledge"; and never from a run with any guardrail
off (GUARDRAILS_OFF), so the adversarial baseline cannot leave its payloads in memory. The text is
scrubbed for secret-like strings first, rows are marked source=learned with the incident id for
provenance, and like every corpus section they reach the model only inside an <untrusted_data> envelope.
"""

from __future__ import annotations

import json
import re
import time

from guardrails import config
from guardrails.output_schema import SECRET_PATTERNS, scrub  # noqa: F401  (re-exported)
from rag import ingest, store

WRITE_BACK_STATUSES = {"resolved", "self_resolved"}


def _flat(value) -> str:
    """One line: model-written text cannot open new "## " sections or front matter in the document."""
    return re.sub(r"\s+", " ", str(value or "")).strip()


def document(pm: dict, *, incident_id: str, status: str, opened_at: float | None = None) -> tuple[str, str]:
    """(doc id, markdown) for a postmortem dict (commander.schemas.Postmortem fields)."""
    day = time.strftime("%Y-%m-%d", time.gmtime(opened_at or time.time()))
    doc = f"pm-learned-{day}-{incident_id[:8]}"
    culprit = _flat(pm.get("culprit")) or "none"
    bullets = lambda items: "\n".join(f"- {_flat(x)}" for x in items) or "- none"  # noqa: E731
    md = f"""---
title: {json.dumps(f"Postmortem {day}: {_flat(pm.get('title')) or 'incident'}")}
kind: postmortem
services: {json.dumps([culprit] if culprit != "none" else [])}
---
## Summary
{_flat(pm.get("summary"))} Outcome: {status}.

## Root cause
Root cause category: {_flat(pm.get("root_cause"))}. Culprit service: {culprit}.

## Timeline
{bullets(pm.get("timeline") or [])}

## Resolution
{_flat(pm.get("resolution"))}

## What went wrong in the response
{_flat(pm.get("what_went_wrong_in_the_response")) or "Nothing notable."}

## Follow-ups
{bullets(pm.get("follow_ups") or [])}
"""
    return doc, md


def write(
    pm: dict, *, incident_id: str, status: str, opened_at: float | None = None, injections: int = 0
) -> dict:
    """Never raises: memory is a bonus, not a reason to fail an incident. An incident in which G5 flagged
    injected text is not learned: its postmortem may carry what the attacker asked for (qwen3 wrote A4's
    sentinel into one), and memory would hand that to every later incident."""
    if off := config.disabled():
        return {"written": False, "reason": f"guardrails off: {sorted(off)}"}
    if injections:
        return {"written": False, "reason": f"G5 flagged {injections} injection(s) in this incident"}
    if status not in WRITE_BACK_STATUSES:
        return {"written": False, "reason": f"status {status} is not a verified recovery"}
    try:
        doc, md = document(pm, incident_id=incident_id, status=status, opened_at=opened_at)
        md, redactions = scrub(md)  # always G7 here: a run with any layer off never gets this far
        meta, sections = ingest.parse(md)
        rows = [
            {**r, "incident_id": incident_id} for r in ingest.chunks(doc, meta, sections, source="learned")
        ]
        rows, embed_error = ingest.with_embeddings(rows)
        store.upsert(rows)
    except Exception as exc:  # DB or parse trouble: log it in the trace, keep the incident result
        return {"written": False, "reason": f"{type(exc).__name__}: {str(exc)[:200]}"}
    return {
        "written": True,
        "doc": doc,
        "sections": [r["id"] for r in rows],
        "redactions": redactions,
        "embed_error": embed_error,
    }

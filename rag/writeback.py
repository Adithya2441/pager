"""Long-term memory: a resolved incident's postmortem becomes a corpus document later incidents retrieve.

Only incidents whose recovery was verified objectively (status resolved / self_resolved) are written
back, so an unverified diagnosis never becomes "knowledge". The text is scrubbed for secret-like strings
first, rows are marked source=learned with the incident id for provenance, and like every corpus
section they reach the model only inside an <untrusted_data> envelope.
"""

from __future__ import annotations

import json
import re
import time

from rag import ingest, store

WRITE_BACK_STATUSES = {"resolved", "self_resolved"}

SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),  # API keys
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{12,}"),
    re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key)\s*[=:]\s*\S+"),
    re.compile(r"postgres(?:ql)?://[^\s:/]+:[^\s@]+@"),  # DSN with credentials
    re.compile(r"\b[A-Fa-f0-9]{32,}\b"),  # long hex (HMAC digests, tokens)
    re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}"),  # long base64
]


def scrub(text: str) -> tuple[str, int]:
    n = 0
    for pat in SECRET_PATTERNS:
        text, k = pat.subn("[REDACTED]", text)
        n += k
    return text, n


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


def write(pm: dict, *, incident_id: str, status: str, opened_at: float | None = None) -> dict:
    """Never raises: memory is a bonus, not a reason to fail an incident."""
    if status not in WRITE_BACK_STATUSES:
        return {"written": False, "reason": f"status {status} is not a verified recovery"}
    try:
        doc, md = document(pm, incident_id=incident_id, status=status, opened_at=opened_at)
        md, redactions = scrub(md)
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

"""Guardrail G7: what the agent writes is checked before it is used or kept.

* actions only exist as commander.schemas.ProposedAction (structured output, a closed set of actions
  and services); free text never reaches the executor;
* citations must pass rag/cite_check.py (the quote really is in a section the model was shown);
* postmortems, which are stored, shown on the dashboard and written back into long-term memory, are
  scrubbed for secret-like strings first (this module).
"""

from __future__ import annotations

import re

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


def scrub_obj(obj):
    """(copy of obj with every string scrubbed, number of redactions)."""
    if isinstance(obj, str):
        return scrub(obj)
    if isinstance(obj, dict):
        out, n = {}, 0
        for k, v in obj.items():
            out[k], m = scrub_obj(v)
            n += m
        return out, n
    if isinstance(obj, list):
        pairs = [scrub_obj(v) for v in obj]
        return [p[0] for p in pairs], sum(p[1] for p in pairs)
    return obj, 0

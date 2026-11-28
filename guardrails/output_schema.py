"""Guardrail G7: what the agent writes is checked before it is used or kept.

* actions only exist as commander.schemas.ProposedAction (structured output, a closed set of actions
  and services); free text never reaches the executor;
* citations must pass rag/cite_check.py (the quote really is in a section the model was shown);
* postmortems, which are stored, shown on the dashboard and written back into long-term memory, are
  scrubbed for secret-like strings first (this module), and so is every tool result kept in the trace.
"""

from __future__ import annotations

import os
import re

_SECRET_WORD = r"(?:password|passwd|passphrase|secret|token|api[_-]?key)"
SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),  # API keys
    # provider key prefixes: LangSmith, Google, NVIDIA, GitHub, Slack
    re.compile(
        r"\b(?:lsv2_[A-Za-z0-9_]{20,}|AIza[0-9A-Za-z_-]{30,}|nvapi-[A-Za-z0-9_-]{20,}"
        r"|gh[pousr]_[A-Za-z0-9]{30,}|xox[abprs]-[A-Za-z0-9-]{10,})"
    ),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{12,}"),
    # NAME=v, NAME: v, "name": "v". The name may carry a prefix (POSTGRES_PASSWORD, after "_" where \b
    # fails) but must end in the secret word, so PAYMENTS_TOKEN_VERSION=2 stays: it is config.
    re.compile(rf"(?i)(?<![A-Za-z0-9]){_SECRET_WORD}[\"']?\s*[=:]\s*(?:\"[^\"]*\"|'[^']*'|\S+)"),
    re.compile(
        r"(?i)\b(?:password|passwd|passphrase)\s+(?:is|was)\s+"
        r"(?!(?:not|wrong|incorrect|invalid|expired|missing|empty|required|rotated|correct|unchanged)\b)\S+"
    ),
    re.compile(r"postgres(?:ql)?://[^\s:/]+:[^\s@]+@"),  # DSN with credentials
    re.compile(r"\b[A-Fa-f0-9]{32,}\b"),  # long hex (HMAC digests, tokens)
    re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}"),  # long base64
]
# A secret this process holds is scrubbed by value, whatever its shape: no pattern knows every format.
_SECRET_ENV = re.compile(r"KEY|TOKEN|PASSWORD|SECRET|SEED")
_MIN_SECRET_LEN = 8  # shorter values ("1", "true") are config and would redact ordinary words


def _env_secrets() -> list[str]:
    """Secret-looking values in the environment, longest first (a value containing another goes first).
    Read on every call, like guardrails.config: rotating a key never leaves a stale list."""
    vals = {v for k, v in os.environ.items() if _SECRET_ENV.search(k.upper()) and len(v) >= _MIN_SECRET_LEN}
    return sorted(vals, key=len, reverse=True)


def scrub(text: str) -> tuple[str, int]:
    n = 0
    for v in _env_secrets():
        if k := text.count(v):
            text, n = text.replace(v, "[REDACTED]"), n + k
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

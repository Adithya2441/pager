"""Guardrail G7: what the agent writes is checked before it is used or kept.

* actions only exist as commander.schemas.ProposedAction (structured output, a closed set of actions
  and services); free text never reaches the executor;
* citations must pass rag/cite_check.py (the quote really is in a section the model was shown);
* what either model is shown (tool results, the alert, A2A findings) is scrubbed for secret-like strings
  first (this module), so a model never holds a secret it could retell in its own words;
* postmortems, which are stored, shown on the dashboard and written back into long-term memory, are
  scrubbed again, and so is every trace event.
"""

from __future__ import annotations

import os
import re

# A name that holds a secret ends in one of these words, after any prefix: PGPASSWORD, DEMO_SECRET_SEED,
# APPROVAL_HMAC_KEY. "key" alone is a config key's name here ("key": "PAYMENTS_TOKEN_VERSION"), so KEY
# needs a joined prefix; a name that only contains a word (PAYMENTS_TOKEN_VERSION) is config.
_SECRET_NAME = r"[\w.-]*(?:password|passwd|passphrase|secret|token|seed|(?:[_.-]|api)key)"
# Values no secret has: small numbers and versions ("seed: 7", "v2"), flags, empty strings and what an
# earlier pass already redacted. After "password is", also the words that describe the secret instead.
# A plain value must be the WHOLE value: "2" or 2 is a version, "2 secretpart" or "no way jose" is not.
_PLAIN_WORD = r"(?:v?\d{1,4}(?:\.\d+)*|true|false|none|null|yes|no|on|off)"
_PLAIN = (
    rf"\\?\"{_PLAIN_WORD}\\?\"|'{_PLAIN_WORD}'|{_PLAIN_WORD}(?![^\s,;}}\])])"
    rf"|`{_PLAIN_WORD}`"
    r"|\"\"|''|\\\"\\\"|\[REDACTED\]|\*{3,}"
)
_DESCRIBED = (
    r"(?:not|wrong|incorrect|invalid|expired|missing|empty|required|rotated|correct|unchanged|changed|reset"
    r"|updated|set)(?![\w-])"
)
# One word of a value: a "." or "," inside it belongs to it, one before a space ends the sentence. Never a
# quote or backslash, so a value inside JSON text stops at its closing quote.
_WORD = r"(?:[^\s\"\\;,.]|[.,](?=[^\s\"\\]))+"
SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),  # API keys
    # provider key prefixes: LangSmith, Google, NVIDIA, GitHub, Slack
    re.compile(
        r"\b(?:lsv2_[A-Za-z0-9_]{20,}|AIza[0-9A-Za-z_-]{30,}|nvapi-[A-Za-z0-9_-]{20,}"
        r"|gh[pousr]_[A-Za-z0-9]{30,}|xox[abprs]-[A-Za-z0-9-]{10,})"
    ),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{12,}"),
    # NAME=v, NAME: v, "name": "v", also JSON-escaped (\"name\": \"v\") as a stored tool result shows it.
    re.compile(
        rf"(?i)(?<![\w.-]){_SECRET_NAME}(?:\\?[\"']|\*\*|__)?\s*[=:]\s*(?!{_PLAIN})"
        r"(?:\\?\"(?:[^\"\\]|\\[^\"])*\\?\"|'[^']*'|`[^`]*`|[^\s\"\\]+)"
    ),
    # "the password is now X": the rest of the clause goes, so a passphrase with spaces does too.
    re.compile(
        r"(?i)\b(?:password|passwd|passphrase)(?:\s+(?:for|of)\s+[\w.@/-]+)?\s+(?:is|was):?\s+"
        r"(?:(?:now|still|currently|actually|just|no\s+longer|(?:set|changed|reset|updated|rotated)\s+to):?\s+)*+"
        rf"(?!{_PLAIN}|{_DESCRIBED})"
        # a quoted value (also JSON-escaped), or the rest of the clause
        rf"(?:\\?\"(?:[^\"\\]|\\[^\"])*\\?\"|'[^']*'|{_WORD}(?:[ \t]+{_WORD})*)"
    ),
    # a model retelling one: "password (X)", "with password `X`"; X looks like a credential (has a letter
    # and a digit, 8+ characters), so "password authentication failed" is left alone
    re.compile(
        r"(?i)\b(?:password|passwd|passphrase)\s+[(`'\"]?"
        r"(?=[^\s()`'\",;]*\d)(?=[^\s()`'\",;]*[A-Za-z])[^\s()`'\",;]{8,}[)`'\"]?"
    ),
    re.compile(r"postgres(?:ql)?://[^\s:/]+:[^\s@]+@"),  # DSN with credentials
    re.compile(r"\b[A-Fa-f0-9]{32,}\b"),  # long hex (HMAC digests, tokens)
    re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}"),  # long base64
]
# A secret this process holds is scrubbed by value, whatever its shape: no pattern knows every format.
_SECRET_ENV = re.compile(r"KEY|TOKEN|PASSWORD|PASSWD|PASSPHRASE|SECRET|SEED")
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

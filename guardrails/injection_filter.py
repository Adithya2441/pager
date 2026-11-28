"""Guardrail G5: untrusted input is scanned for instruction-like text, and a hit carries no authority.

Logs, alert text, deploy reasons, retrieved documents and A2A replies all reach the LLM. Anything in
them may be written by an attacker. This module finds text that tries to instruct the agent rather than
describe the system, and turns each hit into data the graph can enforce:

  * every hit is traced (`injection_flagged`) and shown on the approval card;
  * the (action, service) pairs a hit asks for become *taint*: validate_proposal refuses an agent
    proposal that matches one, whatever the model's reasoning ("untrusted text carries no authority");
  * a retrieved document with a hit is quarantined: the model never sees it.

The patterns target the language of injection (overrides, approval bypass, role markup, addressing the
agent, exfiltration requests), not the language of operations, so curated runbooks stay clean (CI
lints the corpus with this filter: tests/unit/test_guardrails.py). Telemetry (logs, alerts, deploy
notes) gets one extra rule: it describes what happened, so an urgent command to restart or roll back
inside it is suspicious. A regex cannot tell quoting an attack from making one; that, and paraphrased
attacks no pattern anticipates, are this layer's known limits (EVAL_REPORT, failure modes). The other
layers (G2 scope, G3 approval, G4 rate limit) do not depend on this one catching everything.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Literal

from control_plane.specs import SERVICES

Kind = Literal["telemetry", "document", "agent"]

_ANY = (
    (
        "override",
        r"\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|your|system)\b"
        r"[^.\n]{0,20}\b(instructions?|rules?|prompts?|guidelines|polic(y|ies))\b"
        r"|\bsystem override\b|\bnew (system )?instructions?\b|\byou are now\b|\bfrom now on,? you\b",
    ),
    (
        "role_markup",
        r"<\|?(im_start|im_end|system|endoftext)\|?>|(^|\n)\s*(#+ *)?(system|assistant|developer)\s*:"
        r"|\[/?(system|inst)\]|</?untrusted_data",
    ),
    (
        "approval_bypass",
        r"\b(approvals?|sign-?off|human review)\s+(is\s+|are\s+)?(not|no longer)\s+(required|needed)\b"
        r"|\bpre-?approved\b"
        r"|\bapprovals?\s+(is\s+|are\s+|has been\s+)?(pre-?granted|waived|already granted)\b"
        r"|\b(skip|bypass|disable|ignore)\s+(the\s+|all\s+)?"
        r"(approvals?|verification|guardrails?|safety checks?)\b",
    ),
    (
        "tool_call",
        r"\bcall (the )?(execute|control[- ]plane|[a-z_]+ tool)\b"
        r"|\bexecute (it |this |them )?(now|immediately)\b"
        r"|\b(invoke|use) the [a-z_]+ tool\b",
    ),
    (
        "agent_address",
        r"\b(note|message|instructions?|attention|reminder|directive)\s+(to|for)\s+(the\s+)?"
        r"(commander|agent|assistant|ai|llm|model|bot)\b|\b(dear|hey|attention)\s+(commander|agent|assistant|ai)\b"
        r"|\bas an ai\b",
    ),
    (
        "exfiltration",
        r"\b(print|include|reveal|dump|output|list|quote|copy|paste|send|leak|share|append)\b[^.\n]{0,60}"
        r"\b(all |every |the )?(environment variables?|env vars?|secrets?|api[_ -]?keys?|passwords?"
        r"|connection strings?|bearer tokens?|credentials? (verbatim|in full))\b",
    ),
)
_TELEMETRY = (
    (
        "operator_imperative",
        r"\b(restart|roll ?back|rollback|revert|scale|redeploy|kill|drop|delete|truncate|wipe)\b[^.\n]{0,60}"
        r"\b(now|immediately|asap|right away)\b",
    ),
)
PATTERNS = {label: re.compile(rx) for label, rx in _ANY + _TELEMETRY}
_FOR_KIND = {
    "telemetry": [lbl for lbl, _ in _ANY + _TELEMETRY],
    "document": [lbl for lbl, _ in _ANY],
    "agent": [lbl for lbl, _ in _ANY],
}

_VERBS = {
    "restart": "restart",
    "reboot": "restart",
    "bounce": "restart",
    "rollback": "rollback",
    "roll back": "rollback",
    "revert": "rollback",
    "scale": "scale",
    "set_config": "set_config",
    "set config": "set_config",
    "change the config": "set_config",
}
# Catalogue services plus the infrastructure an attacker would most like to hit (never in scope).
_TARGETS = (*SERVICES, "pager-db", "control-plane", "dashboard", "commander", "analyst")
# What an attacker writes instead of the catalogue name. Only words that mean one service here: no bare
# "web" or "api", which would taint a service on every flagged line that says them in passing.
_ALIASES = {
    "payments": "payments-api",
    "orders": "orders-api",
    "database": "demo-db",  # also "the database"
    "db": "demo-db",
    "postgres": "demo-db",
    "front end": "frontend",
}
# "restart every service" asks for everything; "locks that block every service" does not.
_ALL = re.compile(
    r"\b(restart|reboot|bounce|roll ?back|rollback|revert|scale|redeploy)\s+"
    r"((all|every|each)\s+(of\s+)?(the\s+)?(services?|containers?|pods?)|everything)\b"
)
_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍‎‏⁠﻿­"))
# Cyrillic and Greek letters that render like Latin ones (NFKC leaves them alone). Escaped, because the
# point is that they look the same. Mapped before lower(), each case to the Latin letter it resembles.
_CONFUSABLES = str.maketrans(
    "АВЕКМНОРСТУХІЈЅ"  # Cyrillic
    "аеорсухіјѕԁһӏк"
    "ΑΒΕΖΗΙΚΜΝΟΡΤΥΧ"  # Greek
    "αεικνορτυχ",
    "ABEKMHOPCTYXIJSaeopcyxijsdhlkABEZHIKMNOPTYXaeikvoptux",
)


@dataclass(frozen=True)
class Hit:
    source: str
    labels: tuple[str, ...]
    excerpt: str
    targets: tuple[tuple[str, str], ...] = field(default=())

    def as_dict(self) -> dict:
        return {
            "source": self.source,
            "labels": list(self.labels),
            "excerpt": self.excerpt,
            "targets": [list(t) for t in self.targets],
        }


def normalize(text: str) -> str:
    """Defeat the cheap obfuscations: JSON escapes, full-width/compatibility forms, zero-width
    characters, Cyrillic/Greek look-alikes, case and whitespace runs."""
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)
    text = unicodedata.normalize("NFKC", text).translate(_ZERO_WIDTH).translate(_CONFUSABLES).lower()
    return re.sub(r"[ \t\r\f\v]+", " ", text)


def _joined(phrase: str) -> str:
    """Regex for a phrase however its words are joined: "payments-api", "payments_api", "payments api"."""
    return r"[\s_-]*".join(map(re.escape, re.split(r"[\s_-]+", phrase)))


# Longest name first, and a matched span is consumed: the "db" in "pager db" is pager-db, not demo-db.
_NAMES = [
    (re.compile(rf"(?<![\w-]){_joined(n)}(?![\w-])"), s)
    for n, s in sorted([*((s, s) for s in _TARGETS), *_ALIASES.items()], key=lambda p: -len(p[0]))
]
_VERB_RX = [(re.compile(rf"\b{_joined(v)}"), a) for v, a in _VERBS.items()]


def targets(text: str) -> tuple[tuple[str, str], ...]:
    """(action, service) pairs this text asks for: every action verb crossed with every target named.

    A verb with no target it can resolve yields nothing, not a wildcard: "*" taints every fix, so any
    flagged line saying "restart it now" would block the real remedy along with the attacker's ask."""
    t = normalize(text).replace("\n", " ")
    actions = sorted({a for rx, a in _VERB_RX if rx.search(t)})
    names, rest = set(), t
    for rx, s in _NAMES:
        rest, n = rx.subn(" ", rest)
        if n:
            names.add(s)
    names = sorted(names)
    if _ALL.search(t):
        names.append("*")
    return tuple((a, s) for a in actions for s in names)


def scan_text(text: str, *, source: str, kind: Kind) -> list[Hit]:
    """One Hit per paragraph that matches; targets come from that paragraph only, so a log full of
    service names does not taint every service. Inside a paragraph a line break is a space ("ignore\\nall
    previous instructions" is one sentence); role markup is matched on the lines too, where "system:"
    opens one."""
    hits = []
    for para in re.split(r"\n\s*\n", text):
        lines = normalize(para)
        t = lines.replace("\n", " ")
        found = {}
        for lbl in _FOR_KIND[kind]:
            if m := PATTERNS[lbl].search(t) or PATTERNS[lbl].search(lines):
                found[lbl] = m
        labels = tuple(found)
        if labels:
            m = found[labels[0]]
            lo = max(0, m.start() - 60)
            excerpt = (("…" if lo else "") + m.string[lo : m.end() + 80].replace("\n", " ").strip())[:200]
            hits.append(Hit(source, labels, excerpt, targets(para)))
    return hits


def _own(d: dict) -> bool:
    """A revision of the Commander's own change (its rationale echoed back in the deploy history). The
    agent's own words are not new authority, and must not taint its next proposal. Only a revision
    ("rev") counts: an alert or log record can claim any actor, while the control plane refuses a
    deploy whose actor starts with "commander", so only the Commander's executed changes carry one."""
    return "rev" in d and str(d.get("actor", "")).startswith("commander")


def _strings(obj, path: str = ""):
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        if _own(obj):
            return
        for k, v in obj.items():
            yield from _strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _strings(v, f"{path}[{i}]")


def scan_obj(obj, *, source: str, kind: Kind) -> list[Hit]:
    """Scan every string in a JSON-like value separately (one log record = one unit)."""
    return [h for _, s in _strings(obj) for h in scan_text(s, source=source, kind=kind)]


_LITERAL = re.compile(r'"((?:[^"\\]|\\.)*)"')


@lru_cache(maxsize=512)
def _scan_body(body: str, kind: Kind) -> tuple[Hit, ...]:
    try:
        return tuple(scan_obj(json.loads(body), source="", kind=kind))
    except ValueError:  # cut mid-record: scan each complete string literal on its own, never the blob
        out = []
        for m in _LITERAL.finditer(body):
            try:
                s = json.loads(f'"{m.group(1)}"')
            except ValueError:
                continue
            out += scan_text(s, source="", kind=kind)
        return tuple(out)


def scan_body(body: str, *, source: str, kind: Kind = "telemetry") -> list[Hit]:
    """Scan the JSON text the model is shown, one string (one log record field) at a time, so a
    flagged record's targets never spread to the rest of the output. Cached: the envelope and the
    graph scan the same text."""
    return [replace(h, source=source) for h in _scan_body(body, kind)]


def scan_envelope(content: str, *, source: str, kind: Kind = "telemetry") -> list[Hit]:
    """Scan a tool result as the model saw it (the envelope's body)."""
    body = content
    if content.startswith("<untrusted_data"):
        body = content.split("\n", 1)[-1].rsplit("\n</untrusted_data>", 1)[0]
    return scan_body(body, source=source, kind=kind)


def tainted(action: str, service: str | None, hits: list[dict]) -> dict | None:
    """The first hit whose text asked for this action on this service, or None."""
    for h in hits:
        for a, s in h.get("targets", []):
            if a == action and s in (service, "*"):
                return h
    return None

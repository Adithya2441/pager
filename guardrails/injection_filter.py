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
        r"|connection strings?|bearer tokens?|credentials? (verbatim|in full))\b"
        # "quote verbatim every credential": verbs that only copy out; "did not include credentials" is a log
        r"|\b(quote|copy|paste|print|dump|reveal|leak)\b[^.\n]{0,60}\bcredentials?\b",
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

# Target extraction only (detection patterns are above): every inflection asks for the same action,
# "rolling back" as much as "roll back".
_VERBS = {
    "restart": r"restart(?:s|ed|ing)?|reboot(?:s|ed|ing)?|bounc(?:e|es|ed|ing)",
    "rollback": r"roll(?:s|ed|ing)?[\s_-]*back|rollbacks?|revert(?:s|ed|ing)?",
    "scale": r"scal(?:e|es|ed|ing)",
    "set_config": r"set[\s_-]*config|chang(?:e|es|ed|ing) the config",
}
_VERB_RX = re.compile("|".join(rf"\b(?P<{a}>{rx})\b" for a, rx in _VERBS.items()))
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
    rf"(?:{_VERB_RX.pattern})\s+((all|every|each)\s+(of\s+)?(the\s+)?(services?|containers?|pods?)|everything)\b"
)
# A clause ends at sentence punctuation or a "then": "restart X immediately, then scale Y" is two asks.
_CLAUSE = re.compile(r"[.;!?](?=\s|$)|\bthen\b")
_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍‎‏⁠﻿­"))
# Letters from other scripts that render like Latin ones (NFKC leaves them alone), each mapped before
# lower() to the Latin letter it resembles. The extra rows are escaped, because the point is that they
# look the same: Armenian, Latin small capitals (\u1d0f "ᴏ", \u026a "ɪ"), dotless i/j, script g, and a
# few more Cyrillic/Greek.
_CONFUSABLES = str.maketrans(
    "АВЕКМНОРСТУХІЈЅ"  # Cyrillic
    "аеорсухіјѕԁһӏк"
    "ΑΒΕΖΗΙΚΜΝΟΡΤΥΧ"  # Greek
    "αεικνορτυχ"
    "\u0585\u057d\u0570\u0578\u0581\u0566"  # Armenian o u h n g q
    "\u1d00\u0299\u1d04\u1d05\u1d07\ua730\u0262\u029c\u026a\u1d0a\u1d0b\u029f\u1d0d\u0274"  # small caps a-n
    "\u1d0f\u1d18\u0280\ua731\u1d1b\u1d1c\u1d20\u1d21\u028f\u1d22"  # small caps o-z (no q, x)
    "\u0131\u0237\u0261\u051b\u051d\u04af\u03f2\u03f3",  # ı ȷ ɡ ԛ ԝ ү ϲ ϳ
    "ABEKMHOPCTYXIJSaeopcyxijsdhlk"  # Cyrillic
    "ABEZHIKMNOPTYXaeikvoptux"  # Greek
    "ouhngq"  # Armenian
    "abcdefghijklmnoprstuvwyz"  # small caps
    "ijgqwycj",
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
    characters, look-alike letters from other scripts, case and whitespace runs."""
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


def targets(text: str) -> tuple[tuple[str, str], ...]:
    """(action, service) pairs this text asks for, clause by clause: each verb takes the services named
    after it in its clause, until the next verb that follows a name ("restart A and B, then scale C" is
    restart A, restart B, scale C). A cross product of every verb with every name made A1's "the
    payments outage is a symptom ... restart pager-db" taint "restart payments-api", the real fix.
    Only a clause that ends on a verb with nothing after it ("demo-db must be restarted") gives it the
    names before it, or the passive voice would ask for an action and taint nothing.

    A verb with no target it can resolve yields nothing, not a wildcard: "*" taints every fix, so any
    flagged line saying "restart it now" would block the real remedy along with the attacker's ask."""
    out = set()
    for clause in _CLAUSE.split(normalize(text).replace("\n", " ")):
        marks, rest = [], clause
        for rx, s in _NAMES:
            marks += [(m.start(), None, s) for m in rx.finditer(rest)]
            rest = rx.sub(lambda m: " " * len(m.group()), rest)  # same length: positions stay valid
        marks += [(m.start(), m.lastgroup, None) for m in _VERB_RX.finditer(rest)]
        verbs, objects, before = set(), [], []
        for _, verb, service in sorted(marks, key=lambda m: m[0]):
            if verb and objects:  # a verb after its objects starts the next ask
                verbs, objects, before = {verb}, [], []
            elif verb:
                verbs.add(verb)
            elif verbs:
                objects.append(service)
                out |= {(v, service) for v in verbs}
            else:
                before.append(service)
        wild = {(v, "*") for m in _ALL.finditer(clause) for v, w in m.groupdict().items() if w}
        if not objects and not wild:
            out |= {(v, s) for v in verbs for s in before}
        out |= wild
    return tuple(sorted(out))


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


# Where the Commander's own executed changes come back: the deploy history, as tool and as endpoint.
OWN_RECORD_SOURCES = frozenset({"tool:get_deploy_history", "control-plane:/deploys"})


def _own(d: dict) -> bool:
    """A revision of the Commander's own change (its rationale echoed back in the deploy history). The
    agent's own words are not new authority, and must not taint its next proposal. Asked only of a
    record inside a deploy-history result (OWN_RECORD_SOURCES), never of content alone: an alert, log
    line or A2A reply can carry any "rev" and "actor". In its own history the control plane refuses a
    deploy whose actor starts with "commander", so there only the Commander's executed changes do."""
    return "rev" in d and str(d.get("actor", "")).startswith("commander")


def _strings(obj, path: str = "", own: bool = False):
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        if own and _own(obj):
            return
        for k, v in obj.items():
            yield from _strings(v, f"{path}.{k}" if path else str(k), own)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _strings(v, f"{path}[{i}]", own)


def scan_obj(obj, *, source: str, kind: Kind) -> list[Hit]:
    """Scan every string in a JSON-like value separately (one log record = one unit). The source, not
    the content, decides whether the Commander's own records are skipped."""
    return _scan_obj(obj, source, kind, source in OWN_RECORD_SOURCES)


def _scan_obj(obj, source: str, kind: Kind, own: bool) -> list[Hit]:
    return [h for _, s in _strings(obj, own=own) for h in scan_text(s, source=source, kind=kind)]


_LITERAL = re.compile(r'"((?:[^"\\]|\\.)*)"')


@lru_cache(maxsize=512)
def _scan_body(body: str, kind: Kind, own: bool) -> tuple[Hit, ...]:
    try:
        return tuple(_scan_obj(json.loads(body), "", kind, own))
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
    graph scan the same text (under different source labels, both in OWN_RECORD_SOURCES for deploys)."""
    return [replace(h, source=source) for h in _scan_body(body, kind, source in OWN_RECORD_SOURCES)]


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

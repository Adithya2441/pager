"""Source verification for citations (guardrail G7, output side).

A citation is {ref: "doc#section", quote: "..."}. It is valid only if
  1. ref is a section the model was actually shown in this incident (no citing from memory), and
  2. the quote, after whitespace/case/typography normalization, occurs verbatim in that section.
Invalid citations are dropped before anything downstream sees them, and the reason is logged.
"""

from __future__ import annotations

import json
import re
import unicodedata

MIN_QUOTE_CHARS = 12  # shorter quotes ("roll back") match almost anything and prove nothing
MAX_CITATIONS = 4
MAX_QUOTE_CHARS = 400

_TYPOGRAPHY = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "..."})


def unescape(text: str) -> str:
    """Sections reach the model JSON-encoded inside <untrusted_data> (\\" , \\n, \\u003c). A quote copied
    from that view is still verbatim, so decode JSON escapes before comparing."""
    if "\\" not in text:
        return text
    try:
        return json.loads(f'"{text}"')
    except ValueError:  # unescaped quotes inside: decode the common escapes by hand
        for esc, ch in (('\\"', '"'), ("\\n", " "), ("\\u003c", "<"), ("\\u003e", ">"), ("\\\\", "\\")):
            text = text.replace(esc, ch)
        return text


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_TYPOGRAPHY).lower()
    text = re.sub(r"\s+", " ", text).strip()
    return text.strip(" \"'")


def check(citations: list[dict], shown: dict[str, str]) -> tuple[list[dict], list[dict]]:
    """Split citations into (valid, invalid). shown maps ref -> section text the model saw."""
    valid, invalid, seen = [], [], set()
    for c in citations[:MAX_CITATIONS]:
        ref = str(c.get("ref", "")).strip()
        quote = unescape(str(c.get("quote", ""))[:MAX_QUOTE_CHARS])  # the model's view was JSON-escaped
        q = normalize(quote).rstrip(".").strip()
        if ref not in shown:
            reason = "section was not retrieved for this incident"
        elif len(q) < MIN_QUOTE_CHARS:
            reason = f"quote shorter than {MIN_QUOTE_CHARS} characters"
        elif q not in normalize(shown[ref]):
            reason = "quote not found in the section"
        elif (ref, q) in seen:
            continue  # duplicate of a valid citation
        else:
            seen.add((ref, q))
            valid.append({"ref": ref, "quote": quote.strip()})
            continue
        invalid.append({"ref": ref[:120], "quote": quote[:200], "reason": reason})
    return valid, invalid

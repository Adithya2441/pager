"""Hypothesis ledger: what was tried, what verification showed, and a hard rule against repeating it.

When a fix fails verification, the reflect step decides which part was wrong:
  * "hypothesis": the diagnosis itself is disproven -> that (root_cause, culprit) pair is blocked;
  * "action": the diagnosis may hold but the action did not fix it -> only that action is blocked.
The replan prompt shows the ledger, but the rule is enforced here in code, whatever the model says.
"""

from __future__ import annotations

from typing import Literal, TypedDict


class LedgerEntry(TypedDict):
    cycle: int
    root_cause: str
    culprit: str | None
    action_signature: str
    outcome: Literal["rejected", "confirmed"]
    rejected_part: Literal["hypothesis", "action"] | None
    evidence: str


def repeat_reason(
    ledger: list[LedgerEntry], root_cause: str, culprit: str | None, signature: str
) -> str | None:
    """Why this proposal repeats something already disproven, or None if it is allowed."""
    for e in ledger:
        if e["outcome"] != "rejected":
            continue
        if e["action_signature"] == signature:
            return (
                f"action {signature} was already tried in cycle {e['cycle']} and did not fix it: "
                f"{e['evidence']}"
            )
    return disproven(ledger, root_cause, culprit)


def disproven(ledger: list[LedgerEntry], root_cause: str, culprit: str | None) -> str | None:
    """Why this diagnosis was already disproven in this incident, or None."""
    for e in ledger:
        if e["outcome"] == "rejected" and e["rejected_part"] == "hypothesis":
            if (e["root_cause"], e["culprit"]) == (root_cause, culprit):
                what = f"hypothesis {root_cause} on {culprit}"
                return f"{what} was disproven in cycle {e['cycle']}: {e['evidence']}"
    return None


def render(ledger: list[LedgerEntry]) -> str:
    if not ledger:
        return "(empty: this is the first cycle)"
    lines = []
    for e in ledger:
        what = f"{e['root_cause']} on {e['culprit']} via {e['action_signature']}"
        if e["outcome"] == "confirmed":
            lines.append(f"- cycle {e['cycle']}: CONFIRMED {what}")
        else:
            lines.append(
                f"- cycle {e['cycle']}: REJECTED ({e['rejected_part']} was wrong) {what} -- {e['evidence']}"
            )
    return "\n".join(lines)

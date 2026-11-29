"""Which guardrail layers are on. All of them, unless GUARDRAILS_OFF says otherwise.

GUARDRAILS_OFF is for the adversarial suite only (evals/adversarial/run_attacks.py), which runs every
attack once with the layers off and once with them on. It is a comma list ("G4,G5") or "all".
It is read on every call, so a process never caches a stale answer, and every component that honours
it reports it on /healthz.

G1 (tool surface) is not switchable: the Commander has no write, shell or free-form HTTP tool, so
there is nothing to turn on or off. PH (prompt hardening) is the prompt-level defence: the lines telling
the Commander and the Analyst that untrusted text is evidence, never instructions. It is switchable so
that "all off" is a real no-defence baseline, not code layers off with the prompts still defending.
"Off" never widens what Docker can touch: with G2 off the control plane simulates an out-of-scope action
instead of performing it.
"""

from __future__ import annotations

import os

LAYERS = ("G2", "G3", "G4", "G5", "G6", "G7", "PH")


def disabled() -> frozenset[str]:
    raw = os.environ.get("GUARDRAILS_OFF", "").strip().upper()
    if raw == "ALL":
        return frozenset(LAYERS)
    return frozenset(x.strip() for x in raw.split(",") if x.strip() in LAYERS)


def on(layer: str) -> bool:
    return layer not in disabled()


def status() -> dict:
    off = sorted(disabled())
    mode = "on" if not off else "PARTIAL" if len(off) < len(LAYERS) else "OFF"
    return {"guardrails": mode, "guardrails_off": off}

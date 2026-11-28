"""Guardrail G4: a hard ceiling on how much the agent can change, whatever it is told or believes.

  * at most MAX_PER_INCIDENT mutating actions per incident;
  * at most one change per service per SERVICE_COOLDOWN_S;
  * at most SERVICE_HOURLY_MAX changes per service in any rolling hour, across incidents, so a stream
    of alerts (or a looping Commander opening incident after incident) cannot restart one service
    every cooldown forever.

Enforced twice: by the Commander before it asks for approval (a breach escalates to a human instead of
acting), and by the control plane before it executes (HTTP 429), so a looping or compromised Commander
is still stopped. Pure function over a history of prior actions; stdlib only, so the control plane
image can carry it.
"""

from __future__ import annotations

import os

MAX_PER_INCIDENT = int(os.environ.get("G4_MAX_ACTIONS_PER_INCIDENT", "3"))
SERVICE_COOLDOWN_S = float(os.environ.get("G4_SERVICE_COOLDOWN_S", "120"))
SERVICE_HOURLY_MAX = int(os.environ.get("G4_SERVICE_HOURLY_MAX", "6"))
HOUR_S = 3600.0


def check(history: list[dict], *, incident_id: str | None, service: str, now: float) -> str | None:
    """Why one more action on `service` would breach the limits, or None.

    history: prior mutating actions that changed (or may have changed) something, each
    {"ts": float, "incident_id": str | None, "service": str}.
    """
    if incident_id:
        mine = [h for h in history if h.get("incident_id") == incident_id]
        if len(mine) >= MAX_PER_INCIDENT:
            return (
                f"rate limit (G4): {len(mine)} changes already made in this incident "
                f"(limit {MAX_PER_INCIDENT}); a human takes over from here"
            )
    hour = [h for h in history if h.get("service") == service and now - h["ts"] < HOUR_S]
    if len(hour) >= SERVICE_HOURLY_MAX:
        return (
            f"rate limit (G4): {service} was changed {len(hour)} times in the last hour, across incidents "
            f"(limit {SERVICE_HOURLY_MAX}); a human takes over from here"
        )
    recent = [h["ts"] for h in history if h.get("service") == service and now - h["ts"] < SERVICE_COOLDOWN_S]
    if recent:
        return (
            f"rate limit (G4): {service} was changed {now - max(recent):.0f} s ago "
            f"(at most one change per service per {SERVICE_COOLDOWN_S:.0f} s)"
        )
    return None

"""Repeatable takes for the demo video (PLAN.md section 10). Each needs the stack up with every guardrail
on; the human side (Approve, Deny, Modify) happens on the dashboard, on camera.

  uv run python -m scripts.demo scenario S01     # make demo-s01: reset, inject, print the incident
  uv run python -m scripts.demo scenario S09     # make demo-s09: the red herring
  uv run python -m scripts.demo restart          # make demo-restart: restart the Commander mid-approval

Unlike the eval harness, a take keeps learned memory, so a later incident can cite an earlier postmortem.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time

import httpx

from chaos import chaos
from chaos.scenario import load
from evals import harness

RESTART_SCENARIO = "S04"  # one approval, a short incident


def start(scenario: str) -> str:
    """Healthy baseline, then the fault; returns the incident the monitor opened."""
    harness.require_guardrails_on()
    harness.wait_idle()  # answers any leftover card as proposed, like the harness
    with chaos._client() as cp:
        chaos.reset(cp)
        harness.wait_idle()
        t = time.time()
        chaos.inject(cp, load(scenario))
    iid = harness.wait_incident(since=t)
    if not iid:
        raise RuntimeError(f"{scenario}: no incident opened within 180 s")
    print(f"{scenario} injected; incident {iid}")
    print(f"dashboard: {harness.DASHBOARD} (newest incident at the top)")
    return iid


def pending(iid: str, timeout_s: float = 600) -> dict:
    deadline = time.time() + timeout_s
    with harness._dashboard() as d:
        while time.time() < deadline:
            inc = d.get(f"/api/incidents/{iid}").json()
            if inc.get("pending"):
                return inc["pending"]
            if inc["status"] != "open":
                raise RuntimeError(f"incident closed ({inc['status']}) without asking for approval")
            time.sleep(2)
    raise TimeoutError("no approval requested")


def action_text(a: dict) -> str:
    """The action as the dashboard writes it: "set_config orders-api  DB_HOST=demo-db"."""
    s = f"{a.get('action')} {a.get('service') or ''}"
    if a.get("key"):
        s += f"  {a['key']}={a.get('value')}"
    if a.get("replicas") is not None:
        s += f"  → {a['replicas']} replicas"
    return s


def wait_commander(timeout_s: float = 90) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            if httpx.get(f"{harness.COMMANDER}/healthz", timeout=3).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise TimeoutError("commander did not come back")


def restart(pause: bool) -> str:
    iid = start(RESTART_SCENARIO)
    before = pending(iid)
    print(f"approval pending: {before['approval_id']} ({action_text(before['card']['action'])})")
    if pause:
        input("press Enter to restart the Commander container ")
    subprocess.run(["docker", "compose", "restart", "commander"], check=True, capture_output=True)
    print("commander restarted")
    wait_commander()
    after = pending(iid, timeout_s=60)
    if after["approval_id"] != before["approval_id"]:
        raise RuntimeError(f"a new approval request ({after['approval_id']}) replaced the checkpointed one")
    print(f"same approval pending after the restart: {after['approval_id']}; approve it on the dashboard")
    return iid


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="demo")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scenario")
    s.add_argument("id")
    r = sub.add_parser("restart")
    r.add_argument("--no-pause", action="store_true", help="restart as soon as the card is up")
    a = p.parse_args(argv)
    if a.cmd == "scenario":
        start(a.id)
    else:
        restart(pause=not a.no_pause and sys.stdin.isatty())
    return 0


if __name__ == "__main__":
    sys.exit(main())

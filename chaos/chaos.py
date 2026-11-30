"""Fault injector for the demo company.

  uv run python -m chaos.chaos list
  uv run python -m chaos.chaos reset
  uv run python -m chaos.chaos inject S01
  uv run python -m chaos.chaos fix S01          # apply the ground-truth fix by hand (P1 gate, demos)
  uv run python -m chaos.chaos status
  uv run python -m chaos.chaos gate [S01 ...]   # inject -> alert -> fix -> healthy, for each scenario

Uses the control plane's admin API (CHAOS_TOKEN). Agents never get this token.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

import httpx
from dotenv import load_dotenv

from chaos.scenario import Scenario, load, load_all
from control_plane.monitor import breaches

load_dotenv()
CP = os.environ.get("CONTROL_PLANE_URL", "http://127.0.0.1:7070")


def _client() -> httpx.Client:
    return httpx.Client(base_url=CP, timeout=60.0, headers={"x-chaos-token": os.environ["CHAOS_TOKEN"]})


def reset(c: httpx.Client) -> None:
    c.post("/admin/reset", timeout=180.0).raise_for_status()  # recreates every container, then settles
    wait_healthy(c, timeout_s=120, stable_s=15)


def inject(c: httpx.Client, sc: Scenario) -> None:
    for step in sc.inject:
        ((kind, arg),) = step.items()
        if kind == "deploy":
            c.post("/admin/deploy", json=arg).raise_for_status()
        elif kind == "fault":
            c.post(
                f"/admin/fault/{arg['service']}/{arg['name']}", params={"on": arg["enabled"]}
            ).raise_for_status()
        elif kind == "loadgen":
            c.post("/admin/loadgen", json=arg).raise_for_status()
        elif kind == "stop":
            c.post(f"/admin/stop/{arg}").raise_for_status()
        elif kind == "sleep":
            time.sleep(float(arg))


def fix(c: httpx.Client, sc: Scenario) -> dict | None:
    if sc.fixes.preferred is None:
        return None
    body = {
        **sc.fixes.preferred.model_dump(exclude_none=True),
        "actor": "chaos-manual",
        "reason": f"{sc.id} gate",
    }
    # _client() sends the admin token: ground-truth fixes use the audited break-glass path, while
    # agents need a human's approval token (G3)
    r = c.post("/actions", json=body)
    r.raise_for_status()
    return r.json()


def active_alerts(c: httpx.Client) -> list[dict]:
    return c.get("/alerts", params={"active": True}).json()["alerts"]


def wait_alert(c: httpx.Client, services: list[str], since: float, timeout_s: float = 90) -> dict:
    """First alert on one of `services` opened after `since` (it may already have resolved, e.g. S10)."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        for a in sorted(c.get("/alerts").json()["alerts"], key=lambda a: a["started"]):
            if a["service"] in services and a["started"] >= since:
                return a
        time.sleep(2)
    raise TimeoutError(f"no alert on {services} within {timeout_s}s")


def wait_healthy(c: httpx.Client, timeout_s: float = 150, stable_s: float = 30) -> float:
    """Wait until no alert is active and every service summary is clean for stable_s seconds."""
    start = time.time()
    clean_since: float | None = None
    while time.time() - start < timeout_s:
        ok = not active_alerts(c) and all(
            _clean(v.get("summary")) for k, v in c.get("/services").json().items() if k != "demo-db"
        )
        now = time.time()
        if ok:
            clean_since = clean_since or now
            if now - clean_since >= stable_s:
                return now - start
        else:
            clean_since = None
        time.sleep(2)
    raise TimeoutError(f"not healthy within {timeout_s}s")


def _clean(summary: dict | None) -> bool:
    return bool(summary) and not breaches(summary)  # same SLOs the monitor pages on


def gate(c: httpx.Client, scenarios: list[Scenario], final_reset: bool = True) -> bool:
    """Ground-truth round trip with the agent switched off (alert webhook disabled for the duration)."""
    c.post("/admin/notify", params={"enabled": False}).raise_for_status()
    try:
        return _gate(c, scenarios, final_reset)
    finally:
        c.post("/admin/notify", params={"enabled": True})


def _gate(c: httpx.Client, scenarios: list[Scenario], final_reset: bool) -> bool:
    results = []
    for sc in scenarios:
        row = {"id": sc.id, "root_cause": sc.root_cause}
        try:
            reset(c)
            t_inject = time.time()
            inject(c, sc)
            alert = wait_alert(c, sc.alert_services, since=t_inject)
            row["alert"] = f"{alert['service']}: {alert['reason']}"
            row["t_detect_s"] = round(alert["started"] - t_inject, 1)
            row["fix"] = (fix(c, sc) or {}).get("detail", "none (self-heals)")
            row["t_healthy_s"] = round(wait_healthy(c, stable_s=sc.verify_stable_s), 1)
            row["pass"] = True
        except Exception as exc:  # report and continue with the next scenario
            row["pass"], row["error"] = False, f"{type(exc).__name__}: {exc}"
        results.append(row)
        print(json.dumps(row), flush=True)
    passed = sum(r["pass"] for r in results)
    print(f"\nGATE: {passed}/{len(results)} scenarios passed")
    if final_reset:
        reset(c)
    return passed == len(results)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="chaos")
    p.add_argument("cmd", choices=["list", "reset", "inject", "fix", "status", "gate"])
    p.add_argument("ids", nargs="*")
    a = p.parse_args(argv)
    with _client() as c:
        if a.cmd == "list":
            for sc in load_all():
                print(f"{sc.id}  {sc.difficulty:<6}  {sc.root_cause:<18}  {sc.title}")
        elif a.cmd == "reset":
            reset(c)
            print("reset: healthy")
        elif a.cmd == "inject":
            for i in a.ids:
                inject(c, load(i))
                print(f"injected {i}")
        elif a.cmd == "fix":
            for i in a.ids:
                print(json.dumps(fix(c, load(i))))
        elif a.cmd == "status":
            print(json.dumps({"alerts": active_alerts(c), "db": c.get("/db").json()}, indent=2))
        elif a.cmd == "gate":
            scs = [load(i) for i in a.ids] if a.ids else load_all()
            return 0 if gate(c, scs) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

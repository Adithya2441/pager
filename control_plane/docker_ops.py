"""Docker operations behind the control plane. Nothing else in the system holds the Docker socket.

Every container operation re-checks the demo label (scope.is_demo_container), so even a bug in the
API layer cannot reach pager-db, the control plane itself, or anything else on the host.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime

import docker
from docker.models.containers import Container

from control_plane import scope
from control_plane.specs import DEMO_LABEL, IMAGE, NETWORK, SERVICE_LABEL, SERVICES, ServiceDef
from control_plane.state import Revision

# Env shared by every demo container; secrets come from the control plane's own environment. Never
# CHAOS_TOKEN: the demo workloads write the logs the agent reads (untrusted), so they get only their own
# hook token, which opens their /_chaos endpoints and nothing on the control plane.
_SHARED_ENV_KEYS = ("DEMO_CHAOS_TOKEN", "DEMO_SECRET_SEED")


class DockerOps:
    def __init__(self, client: docker.DockerClient | None = None):
        self.client = client or docker.from_env()

    # --- queries -----------------------------------------------------------------------------

    def containers(self, service: str, *, all_states: bool = True) -> list[Container]:
        found = self.client.containers.list(all=all_states, filters={"label": f"{SERVICE_LABEL}={service}"})
        return sorted((c for c in found if scope.is_demo_container(c.labels)), key=lambda c: c.name)

    def status(self, service: str) -> list[dict]:
        out = []
        for c in self.containers(service):  # list() already inspected each container
            st = c.attrs["State"]
            out.append(
                {
                    "container": c.name,
                    "state": st.get("Status"),
                    "running": st.get("Running", False),
                    "exit_code": st.get("ExitCode"),
                    "oom_killed": st.get("OOMKilled", False),
                    "restart_count": c.attrs.get("RestartCount", 0),
                    "mem_limit_mb": round(c.attrs["HostConfig"]["Memory"] / 2**20)
                    if c.attrs.get("HostConfig", {}).get("Memory")
                    else None,
                    "started_at": st.get("StartedAt"),
                    "image_version": c.labels.get("pager.version"),
                }
            )
        return out

    def oom_events(self):
        """(service, unix time) for every OOM kill of a demo container, as Docker reports it. Blocks.
        The State.OOMKilled flag cannot show these: the on-failure policy restarts the container at
        once, and the new run starts with the flag cleared."""
        events = self.client.events(
            decode=True, filters={"type": "container", "event": "oom", "label": SERVICE_LABEL}
        )
        for ev in events:
            attrs = ev.get("Actor", {}).get("Attributes", {})
            if scope.is_demo_container(attrs) and attrs.get(SERVICE_LABEL):
                yield attrs[SERVICE_LABEL], float(ev.get("time", time.time()))

    def logs(self, service: str, since_s: int = 300, limit: int = 200) -> list[dict]:
        since = int(time.time() - since_s)
        records: list[dict] = []
        for c in self.containers(service):
            raw = c.logs(since=since, timestamps=True, tail=limit).decode(errors="replace")
            for line in raw.splitlines():
                records.append(_parse_log(line, c.name))
        records.sort(key=lambda r: r.get("ts") or 0)
        return records[-limit:]

    def memory_mb(self, container: Container) -> float | None:
        try:
            stats = container.stats(stream=False)
            return round(stats["memory_stats"]["usage"] / 2**20, 1)
        except (KeyError, docker.errors.APIError):
            return None

    # --- mutations (callers must already have passed scope.check) -----------------------------

    def apply(self, svc: ServiceDef, rev: Revision) -> list[str]:
        """Replace the service's containers with ones built from this revision."""
        assert svc.managed, f"{svc.name} is not managed by the control plane"
        for c in self.containers(svc.name):
            c.remove(force=True)
        names = []
        for i in range(1, rev.replicas + 1):
            name = f"pager-{svc.name}-{i}"
            env = {
                "SERVICE_NAME": svc.role,
                "APP_VERSION": rev.version,
                **{k: os.environ.get(k, "") for k in _SHARED_ENV_KEYS},
                **svc.extra_env,
                **rev.config,
            }
            self.client.containers.run(
                IMAGE,
                name=name,
                detach=True,
                environment=env,
                labels={
                    DEMO_LABEL: "true",
                    SERVICE_LABEL: svc.name,
                    "pager.version": rev.version,
                    "pager.rev": str(rev.rev),
                },
                network=NETWORK,
                networking_config={NETWORK: self.client.api.create_endpoint_config(aliases=[svc.alias])},
                mem_limit=svc.mem_limit,
                restart_policy={"Name": "on-failure"},
                hostname=name,
            )
            names.append(name)
        return names

    def restart(self, service: str) -> list[str]:
        names = []
        for c in self.containers(service):
            c.restart(timeout=5)
            names.append(c.name)
        if not names:
            raise RuntimeError(f"no containers found for {service}")
        return names

    def stop(self, service: str) -> list[str]:
        """Chaos-only: stop containers as if the host evicted them."""
        names = []
        for c in self.containers(service, all_states=False):
            c.stop(timeout=2)
            names.append(c.name)
        return names


def _parse_log(line: str, container: str) -> dict:
    """Parse one `docker logs --timestamps` line. Docker's own timestamp is the fallback `ts`, so
    plain-text lines (Postgres) can be filtered by time like the JSON ones."""
    stamp, _, body = line.partition(" ")
    docker_ts = _rfc3339(stamp)
    if docker_ts is None:  # no timestamp prefix
        body = line
    try:
        rec = json.loads(body)
        if isinstance(rec, dict):
            rec.setdefault("ts", docker_ts)
            rec["container"] = container
            return rec
    except json.JSONDecodeError:
        pass
    return {"ts": docker_ts, "level": "RAW", "msg": body[:500], "container": container}


def _rfc3339(stamp: str) -> float | None:
    try:
        # docker: 2026-11-27T22:03:16.427123456Z (nanoseconds) -> trim to microseconds
        head, _, frac = stamp.rstrip("Z").partition(".")
        return datetime.fromisoformat(f"{head}.{(frac + '000000')[:6]}+00:00").timestamp()
    except ValueError:
        return None


def all_service_names() -> list[str]:
    return list(SERVICES)

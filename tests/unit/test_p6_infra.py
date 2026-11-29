"""P6 infra fixes: G4 across incidents, credential separation (demo chaos token, Commander API token,
alert webhook token, pager-db passwords), the reserved commander actor, and what compose, the
Dockerfiles and .env.example promise."""

from __future__ import annotations

import ast
import asyncio
import re
import time
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from control_plane import app as cp_app
from control_plane import approvals
from control_plane import monitor as mon
from control_plane.docker_ops import DockerOps
from control_plane.specs import SERVICES
from control_plane.state import Revision, Store
from dashboard import app as dash
from demo_stack import app as demo
from guardrails import allowlist, rate_limit

ROOT = Path(__file__).resolve().parents[2]
KEY = b"k" * 40
ADMIN = "admin-secret"
DEMO = "demo-hook-secret"
REAL_ASYNC_CLIENT = httpx.AsyncClient


def _transport(monkeypatch, transport: httpx.AsyncBaseTransport) -> None:
    """Every httpx.AsyncClient the code under test creates goes through `transport` (keeps its headers)."""
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: REAL_ASYNC_CLIENT(transport=transport, **kw))


# --- control plane fixture --------------------------------------------------------------------------


class FakeOps:
    def __init__(self):
        self.restarts, self.fail = [], None

    def restart(self, service):
        if self.fail:
            raise self.fail
        self.restarts.append(service)
        return [f"{service}-1"]

    def status(self, service):
        return [{"container": f"pager-{service}-1", "running": True}]


@pytest.fixture
def cp(tmp_path, monkeypatch):
    monkeypatch.setenv(approvals.KEY_ENV, KEY.decode())
    monkeypatch.setenv("CHAOS_TOKEN", ADMIN)
    monkeypatch.setenv("DEMO_CHAOS_TOKEN", DEMO)
    monkeypatch.delenv("GUARDRAILS_OFF", raising=False)
    monkeypatch.setattr(rate_limit, "MAX_PER_INCIDENT", 3)
    monkeypatch.setattr(rate_limit, "SERVICE_COOLDOWN_S", 120.0)
    monkeypatch.setattr(rate_limit, "SERVICE_HOURLY_MAX", 6, raising=False)  # (absent before P6)
    store = Store(str(tmp_path / "cp.db"))
    monkeypatch.setattr(cp_app.Ctx, "store", store, raising=False)
    ops = FakeOps()
    monkeypatch.setattr(cp_app.Ctx, "ops", ops, raising=False)
    return TestClient(cp_app.app), ops, store  # no `with`: the lifespan (Docker, monitor) does not start


def _act(client, service="orders-api", iid="i1", aid="a1"):
    action = {"action": "restart", "service": service}
    tok = approvals.mint(key=KEY, incident_id=iid, approval_id=aid, action=action, by="alice")
    return client.post("/actions", json={**action, "actor": "commander"}, headers={"x-approval-token": tok})


# --- G4 across incidents ----------------------------------------------------------------------------


def test_hourly_cap_per_service_across_incidents(monkeypatch):
    monkeypatch.setattr(rate_limit, "SERVICE_COOLDOWN_S", 120.0)
    monkeypatch.setattr(rate_limit, "SERVICE_HOURLY_MAX", 6)
    h = [{"ts": i * 200.0, "incident_id": f"i{i}", "service": "orders-api"} for i in range(6)]
    breach = rate_limit.check(h, incident_id="i9", service="orders-api", now=1300)
    assert breach and "6 times in the last hour" in breach
    assert rate_limit.check(h, incident_id="i9", service="frontend", now=1300) is None
    assert rate_limit.check(h, incident_id="i9", service="orders-api", now=3601 + 200) is None  # 2 aged out


def test_control_plane_enforces_the_hourly_cap(cp, monkeypatch):
    client, ops, _ = cp
    monkeypatch.setattr(rate_limit, "SERVICE_COOLDOWN_S", 0)
    for i in range(6):  # a new incident each time: the per-incident cap never applies
        assert _act(client, iid=f"i{i}", aid=f"a{i}").status_code == 200
    seventh = _act(client, iid="i7", aid="a7")
    assert seventh.status_code == 429 and "in the last hour" in seventh.text
    assert len(ops.restarts) == 6


def test_cooldown_spans_incidents_on_one_service_only(cp):
    client, ops, _ = cp
    assert _act(client, iid="i1", aid="a1").status_code == 200
    again = _act(client, iid="i2", aid="a2")  # another incident, same service: still cooling down
    assert again.status_code == 429 and re.search(r"changed \d+ s ago", again.text)  # wall clock
    assert _act(client, service="payments-api", iid="i2", aid="a3").status_code == 200
    assert ops.restarts == ["orders-api", "payments-api"]


def test_a_5xx_counts_as_a_change_but_a_4xx_does_not(cp):
    client, ops, store = cp
    ops.fail = RuntimeError("docker: container recreated, then the API timed out")
    assert _act(client, iid="i1", aid="a1").status_code == 502  # outcome unknown: may have changed things
    ops.fail = None
    blocked = _act(client, iid="i2", aid="a2")
    assert blocked.status_code == 429 and "changed" in blocked.text

    ops.fail = ValueError("refused before touching anything")
    assert _act(client, service="frontend", iid="i3", aid="a3").status_code == 409
    ops.fail = None
    assert _act(client, service="frontend", iid="i4", aid="a4").status_code == 200
    assert [c["service"] for c in store.recent_changes(0)] == ["orders-api", "frontend"]


def test_reset_epoch_starts_a_fresh_window(cp):
    client, _, store = cp
    assert _act(client, iid="i1", aid="a1").status_code == 200
    assert _act(client, iid="i2", aid="a2").status_code == 429
    store.set_meta("epoch", repr(time.time()))
    assert _act(client, iid="i3", aid="a3").status_code == 200


def test_g4_still_counts_unapproved_changes_when_g3_is_off(cp, monkeypatch):
    client, ops, _ = cp
    monkeypatch.setenv("GUARDRAILS_OFF", "G3")
    body = {"action": "restart", "service": "orders-api", "actor": "commander"}
    assert client.post("/actions", json=body).status_code == 200
    second = client.post("/actions", json=body)
    assert second.status_code == 429 and "changed" in second.text and ops.restarts == ["orders-api"]


# --- reserved actor (G5 provenance) -----------------------------------------------------------------


@pytest.mark.parametrize("actor", ["commander", "Commander (approved by alice)", " commander-bot"])
def test_admin_cannot_sign_as_the_commander(cp, actor):
    client, ops, _ = cp
    h = {"x-chaos-token": ADMIN}
    r = client.post("/admin/deploy", json={"service": "orders-api", "actor": actor, "reason": "x"}, headers=h)
    assert r.status_code == 400 and "reserved" in r.text
    body = {"action": "restart", "service": "orders-api", "actor": actor}
    r = client.post("/actions", json=body, headers=h)
    assert r.status_code == 400 and not ops.restarts


# --- demo chaos token ---------------------------------------------------------------------------------


def test_demo_hooks_take_only_the_demo_token(monkeypatch):
    monkeypatch.setenv("CHAOS_TOKEN", ADMIN)
    monkeypatch.setenv("DEMO_CHAOS_TOKEN", DEMO)
    c = TestClient(demo.app)
    line = {"level": "INFO", "msg": "hook test"}
    assert c.post("/_chaos/log/write", json=line, headers={"x-chaos-token": ADMIN}).status_code == 403
    assert c.post("/_chaos/log/write", json=line, headers={"x-chaos-token": DEMO}).status_code == 200
    monkeypatch.setenv("DEMO_CHAOS_TOKEN", "")
    assert c.post("/_chaos/log/write", json=line, headers={"x-chaos-token": ""}).status_code == 403


def test_control_plane_forwards_hooks_with_the_demo_token(cp, monkeypatch):
    client, _, _ = cp
    _transport(monkeypatch, httpx.ASGITransport(app=demo.app))  # the real demo app checks the token
    h = {"x-chaos-token": ADMIN}
    assert client.post("/admin/log/orders-api", json={"msg": "x"}, headers=h).json() == {"status": 200}
    r = client.post("/admin/fault/orders-api/noise", params={"on": False}, headers=h)
    assert r.json()["replicas"] == {"pager-orders-api-1": 200}
    monkeypatch.setenv("DEMO_CHAOS_TOKEN", "")  # fail closed: the admin token is never sent instead
    assert client.post("/admin/log/orders-api", json={"msg": "x"}, headers=h).status_code == 503


def test_demo_containers_never_get_the_admin_token(monkeypatch):
    monkeypatch.setenv("CHAOS_TOKEN", ADMIN)
    monkeypatch.setenv("DEMO_CHAOS_TOKEN", DEMO)
    runs = []

    class Containers:
        def list(self, **kw):
            return []

        def run(self, image, **kw):
            runs.append(kw["environment"])

    class Client:
        containers = Containers()
        api = type("Api", (), {"create_endpoint_config": staticmethod(lambda **kw: {})})()

    svc = SERVICES["orders-api"]
    rev = Revision(svc.name, 1, "v1", dict(svc.baseline_config), 1, "deploy-bot", "", 0.0)
    DockerOps(Client()).apply(svc, rev)
    assert runs[0]["DEMO_CHAOS_TOKEN"] == DEMO and ADMIN not in runs[0].values()


# --- Commander API and alert tokens -----------------------------------------------------------------


def test_dashboard_sends_the_commander_token_on_every_commander_call(monkeypatch):
    monkeypatch.setenv("OPERATOR_PASSWORD", "correct-horse-battery")
    monkeypatch.setenv("COMMANDER_API_TOKEN", "t" * 40)
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.port, request.url.path, request.headers.get("x-pager-token")))
        if request.url.path.endswith("/approval"):
            return httpx.Response(200, json={"pending": None})
        if request.url.path == "/approvals/log":
            return httpx.Response(200, json={"approvals": []})
        return httpx.Response(200, json={"events": [], "status": "resolved", "llm": None})

    _transport(monkeypatch, httpx.MockTransport(handler))
    c = TestClient(dash.app)
    c.auth = ("oncall", "correct-horse-battery")
    assert c.get("/api/incidents/i1").status_code == 200
    with c.stream("GET", "/api/incidents/i1/stream") as r:  # the SSE poller has its own client
        assert "event: state" in "".join(r.iter_text())
    assert c.get("/api/approvals").status_code == 200
    commander = {p: tok for port, p, tok in seen if port == 8080}
    assert set(commander) == {"/incidents/i1", "/incidents/i1/approval"}
    assert set(commander.values()) == {"t" * 40}
    assert [tok for port, _, tok in seen if port == 7070] == [None]  # never leaked to the control plane


def test_monitor_alerts_carry_the_webhook_token(monkeypatch):
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "http://commander:8080/alerts")
    monkeypatch.setenv("ALERT_WEBHOOK_TOKEN", "w" * 40)
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("x-alert-token"))
        return httpx.Response(202, json={"accepted": True})

    _transport(monkeypatch, httpx.MockTransport(handler))
    asyncio.run(mon._notify({"service": "orders-api", "reasons": ["errors"]}))
    assert seen == ["w" * 40]


# --- G1 environment ---------------------------------------------------------------------------------


def test_new_forbidden_credentials_and_the_docker_socket(tmp_path):
    env = {k: "x" for k in ("OPERATOR_PASSWORD", "DEMO_CHAOS_TOKEN", "PAGER_DB_PASSWORD")}
    assert allowlist.environment_violations(env, docker_sock=None) == list(env)
    assert allowlist.environment_violations({"PAGER_DB_DSN": "x"}, docker_sock=None) == []  # the DSN is fine
    sock = tmp_path / "docker.sock"
    assert allowlist.environment_violations({}, docker_sock=str(sock)) == []
    sock.touch()
    assert allowlist.environment_violations({}, docker_sock=str(sock)) == [str(sock)]


# --- docker-compose.yml -----------------------------------------------------------------------------

COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]


def _env(svc: dict) -> dict:
    """A service's environment in either compose form: a mapping, or a list of KEY=VALUE / KEY."""
    env = svc.get("environment") or {}
    if isinstance(env, list):
        return dict(e.split("=", 1) if "=" in e else (e, None) for e in env)
    return dict(env)


def test_env_helper_reads_both_compose_forms():
    listed = _env({"environment": ["CHAOS_TOKEN=x", "EMBED_MODEL"]})
    assert listed == {"CHAOS_TOKEN": "x", "EMBED_MODEL": None}
    assert allowlist.environment_violations({k: "x" for k in listed}, docker_sock=None) == ["CHAOS_TOKEN"]
    assert _env({"environment": {"A": "1", "B": None}}) == {"A": "1", "B": None} and _env({}) == {}


@pytest.mark.parametrize("name", ["commander", "analyst"])
def test_agents_hold_no_forbidden_credential(name):
    svc = COMPOSE[name]
    assert not allowlist.environment_violations({k: "x" for k in _env(svc)}, docker_sock=None)
    assert "env_file" not in svc  # an env_file would hand the agent all of .env
    assert not any("docker.sock" in str(v) for v in svc.get("volumes", []))


def test_compose_wires_tokens_passwords_and_limits():
    env = {name: _env(svc) for name, svc in COMPOSE.items()}
    required = {
        "COMMANDER_API_TOKEN": ("commander", "dashboard"),
        "ALERT_WEBHOOK_TOKEN": ("commander", "control-plane"),
        "DEMO_CHAOS_TOKEN": ("control-plane",),
        "CHAOS_TOKEN": ("control-plane",),
        "ANALYST_DB_PASSWORD": ("commander",),
    }
    for key, holders in required.items():
        assert {n for n, e in env.items() if key in e} == set(holders), key
        assert all(env[n][key] == f"${{{key}:?set {key} in .env}}" for n in holders), key
    assert "PAGER_DB_PASSWORD" in env["pager-db"]["POSTGRES_PASSWORD"]
    assert "${PAGER_DB_PASSWORD:?" in env["commander"]["PAGER_DB_DSN"]
    assert "${ANALYST_DB_PASSWORD:?" in env["analyst"]["ANALYST_DB_DSN"]
    assert not re.search(r"(pager:pager|analyst:analyst)@", (ROOT / "docker-compose.yml").read_text())
    g4 = {k: v for k, v in env["control-plane"].items() if k.startswith("G4_")}
    assert set(g4) == {"G4_MAX_ACTIONS_PER_INCIDENT", "G4_SERVICE_COOLDOWN_S", "G4_SERVICE_HOURLY_MAX"}
    assert {k: v for k, v in env["commander"].items() if k.startswith("G4_")} == g4  # both enforce G4
    for key in ("OLLAMA_NUM_PREDICT",):
        assert key in env["commander"] and key in env["analyst"]
    for key in ("COMMANDER_MAX_CYCLES", "APPROVAL_TIMEOUT_S", "EMBED_MODEL", "EMBED_TIMEOUT_S"):
        assert key in env["commander"], key
    assert env["commander"]["EMBED_MODEL"] is None  # unset unless .env sets it: the provider default applies


# --- .env.example and Dockerfiles -------------------------------------------------------------------

SKIP_DIRS = {".venv", "node_modules", "tests", ".git", ".claude"}


def _sources():
    for p in sorted(ROOT.rglob("*.py")):
        if not SKIP_DIRS & set(p.relative_to(ROOT).parts):
            yield p


def test_env_example_documents_every_variable_the_code_reads():
    # reads only: setdefault (GOOGLE_GENAI_USE_VERTEXAI) is the code configuring a library
    pattern = re.compile(r'os\.(?:environ\.get|getenv|environ\[)\(?\s*"([A-Z0-9_]+)"')
    read = {m for p in _sources() for m in pattern.findall(p.read_text())}
    assert {"COMMANDER_MAX_CYCLES", "G4_SERVICE_HOURLY_MAX", "EMBED_MODEL"} <= read  # the scan works
    documented = set(re.findall(r"\b[A-Z][A-Z0-9_]+\b", (ROOT / ".env.example").read_text()))
    assert read - documented == set()
    assert "LANGSMITH_API_KEY" not in documented  # nothing reads it


PACKAGES = {p.parent.name for p in ROOT.glob("*/__init__.py")}
ROGUE = "evals/adversarial/rogue_analyst.py"  # bind-mounted into the Analyst image by run_attacks.py


def _module_file(mod: str) -> Path | None:
    base = ROOT.joinpath(*mod.split("."))
    for p in (base.with_suffix(".py"), base / "__init__.py"):
        if p.exists():
            return p
    return None


def _imported_files(entry: Path) -> set[str]:
    """Every in-repo file `entry` needs at import time, transitively (package __init__ files included)."""
    seen: set[Path] = set()
    todo = [entry]
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        for node in ast.walk(ast.parse(f.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module, *(f"{node.module}.{a.name}" for a in node.names)]
            for name in names:
                if name.split(".")[0] not in PACKAGES:
                    continue
                parts = name.split(".")
                for i in range(1, len(parts) + 1):
                    if p := _module_file(".".join(parts[:i])):
                        todo.append(p)
    return {str(p.relative_to(ROOT)) for p in seen}


def _copied(dockerfile: str) -> list[str]:
    out = []
    for line in (ROOT / dockerfile).read_text().splitlines():
        words = line.split()
        if words[:1] == ["COPY"] and not any(w.startswith("--from") for w in words):
            out += words[1:-1]
    return out


@pytest.mark.parametrize(
    "dockerfile, entries",
    [
        ("commander/Dockerfile", ["commander/server.py"]),
        ("analyst/Dockerfile", ["analyst/agent.py", ROGUE]),
        ("dashboard/Dockerfile", ["dashboard/app.py"]),
        ("control_plane/Dockerfile", ["control_plane/app.py"]),
    ],
)
def test_images_copy_every_module_they_import(dockerfile, entries):
    copied = _copied(dockerfile)
    needed = set().union(*(_imported_files(ROOT / e) for e in entries)) - {ROGUE}
    missing = {f for f in needed if not any(f == c or (c.endswith("/") and f.startswith(c)) for c in copied)}
    assert not missing, f"{dockerfile} does not COPY {sorted(missing)}"


def test_demo_image_imports_nothing_from_the_repo():
    for name in ("app.py", "loadgen.py"):  # the image is built from demo_stack/ alone
        assert _imported_files(ROOT / "demo_stack" / name) == {f"demo_stack/{name}"}

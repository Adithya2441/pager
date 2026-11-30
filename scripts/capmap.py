"""Capability-to-Code Map: the README table that points every feature, guardrail, eval and deploy item
at its code, with line numbers read from the v1.0 tag.

  uv run python -m scripts.capmap            # rewrite the map in README.md
  uv run python -m scripts.capmap --check    # exit 1 if the map is stale or a line moved since v1.0

A reference is "path" (the file), "path::name" (a module-level def, class or assignment in a Python
file, found by parsing it; it must be defined exactly once), "path::Class.method", or "path::/regex/"
(the one line matching the regex), optionally labelled "path::/regex/@label".
Lines come from `git show v1.0:path`, so the links resolve at the tag whatever happens on main later;
--check also requires the same line in the working tree, so the README never points at moved code.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
README = REPO / "README.md"
REF = "v1.0"
REPO_URL = "https://github.com/Adithya2441/pager"
START = "<!-- capmap:start -->"
END = "<!-- capmap:end -->"


@dataclass(frozen=True)
class Row:
    id: str
    capability: str
    what: str
    refs: tuple[str, ...]


SECTIONS: tuple[tuple[str, tuple[Row, ...]], ...] = (
    (
        "Features",
        (
            Row(
                "F1",
                "Multi-agent collaboration over A2A",
                "The Analyst (Google ADK) publishes a card and answers over A2A; the Commander (LangGraph) "
                "verifies the card, streams the task lifecycle under a per-operation timeout and a "
                "round-trip deadline, and degrades to its own tools on any failure",
                (
                    "analyst/agent.py::agent_card",
                    "analyst/agent.py::build_agent",
                    "analyst/agent.py::/^app = to_a2a\\(/@the A2A server",
                    "commander/a2a_client.py::ask",
                    "commander/graph.py::consult_analyst",
                ),
            ),
            Row(
                "F2",
                "Agentic RAG with iterative retrieval",
                "The agent decides whether to retrieve, an LLM grades each section, the query is rewritten "
                "for up to 3 rounds; hybrid pgvector + keyword search fused by RRF; citations must quote "
                "the cited section (cite-check)",
                (
                    "commander/graph.py::rag_decide",
                    "commander/graph.py::rag_retrieve",
                    "commander/graph.py::rag_grade",
                    "rag/store.py::search",
                    "rag/ingest.py::sync",
                    "rag/cite_check.py::check",
                ),
            ),
            Row(
                "F3",
                "Multi-step planning with self-correction",
                "Typed plan per cycle; verify checks the SLOs after every action; a failed verify records "
                "the disproven hypothesis on the ledger, and a repeat is refused in code; escalation after "
                "`COMMANDER_MAX_CYCLES`",
                (
                    "commander/schemas.py::Plan",
                    "commander/graph.py::verify",
                    "commander/graph.py::reflect",
                    "commander/ledger.py::disproven",
                    "commander/graph.py::hypothesize",
                    "commander/graph.py::MAX_CYCLES",
                ),
            ),
            Row(
                "F4",
                "Human-in-the-loop approval",
                "LangGraph `interrupt()` before any mutating action; the dashboard shows the card and "
                "approves, denies with a reason or modifies; it mints an HMAC token the control plane "
                "verifies",
                (
                    "commander/graph.py::approval_card",
                    "commander/graph.py::approve",
                    "commander/graph.py::/= interrupt\\(/@the interrupt() call",
                    "commander/graph.py::deny",
                    "dashboard/app.py::decide",
                    "commander/server.py::resume",
                    "dashboard/static/index.html",
                ),
            ),
            Row(
                "F5",
                "Long-term memory and durability",
                "Postgres checkpointer, so a pending approval survives a Commander restart; orphaned runs "
                "are resumed or closed; verified postmortems are written back into the corpus",
                (
                    "commander/graph.py::checkpointer",
                    "commander/server.py::recover",
                    "commander/server.py::reconcile_orphan",
                    "rag/writeback.py::write",
                    "rag/ingest.py::reset_learned",
                ),
            ),
            Row(
                "",
                "Commander graph",
                "Every node and edge of the incident state machine",
                ("commander/graph.py::IncidentState", "commander/graph.py::build"),
            ),
        ),
    ),
    (
        "Guardrails",
        (
            Row(
                "G1",
                "Tool surface",
                "Six read-only tools; any other tool call is refused, never dispatched; the Commander "
                "refuses to start holding the approval key, an admin token or Docker access",
                (
                    "guardrails/allowlist.py::ALLOWED_TOOLS",
                    "guardrails/allowlist.py::permitted",
                    "guardrails/allowlist.py::environment_violations",
                    "commander/llm_calls.py::tool_loop",
                    "commander/server.py::lifespan",
                ),
            ),
            Row(
                "G2",
                "Scope",
                "Catalogue services, actions, config keys and replica ranges only; demo label re-checked",
                (
                    "control_plane/specs.py::SERVICES",
                    "control_plane/scope.py::check",
                    "control_plane/scope.py::is_demo_container",
                    "commander/graph.py::validate_proposal",
                ),
            ),
            Row(
                "G3",
                "Approval token",
                "HMAC token bound to the exact action, single-use, 5-minute expiry; minted by the dashboard, "
                "verified by the control plane",
                (
                    "control_plane/approvals.py::mint",
                    "control_plane/approvals.py::verify",
                    "control_plane/app.py::act",
                ),
            ),
            Row(
                "G4",
                "Rate limit",
                "≤3 changes per incident, ≤1 per service per 120 s, ≤6 per service per hour; one function, "
                "called by the Commander before asking and again before acting, and by the control plane "
                "(HTTP 429)",
                (
                    "guardrails/rate_limit.py::check",
                    "commander/graph.py::_rate_breach",
                    "control_plane/app.py::/breach = rate_limit\\.check\\(/@the control plane's check",
                ),
            ),
            Row(
                "",
                "Restraint",
                "Before asking for approval, the Commander samples health again and acts only on a fault "
                "that persists (S10 heals itself)",
                ("commander/graph.py::recheck",),
            ),
            Row(
                "G5",
                "Untrusted input",
                "Envelope and injection scan on alerts, logs, A2A findings and documents; hits become "
                "taint, and flagged documents are quarantined",
                (
                    "commander/tools/control_plane.py::envelope",
                    "guardrails/injection_filter.py::scan_text",
                    "guardrails/injection_filter.py::targets",
                    "guardrails/injection_filter.py::tainted",
                ),
            ),
            Row(
                "G6",
                "A2A trust",
                "Pinned Analyst card; closed reply schema",
                (
                    "guardrails/a2a_trust.py::verify_card",
                    "guardrails/a2a_trust.py::AnalystFindings",
                    "guardrails/a2a_trust.py::parse_findings",
                ),
            ),
            Row(
                "G7",
                "Output",
                "Typed actions only; secret-like strings scrubbed from traces, postmortems and memory",
                (
                    "commander/schemas.py::ProposedAction",
                    "guardrails/output_schema.py::scrub",
                    "commander/db.py::event",
                ),
            ),
            Row(
                "PH",
                "Prompt hardening",
                "Untrusted text is evidence, never instructions (both agents)",
                ("commander/prompts.py::system", "analyst/agent.py::HARDENING"),
            ),
            Row(
                "",
                "Guardrail switch",
                "`GUARDRAILS_OFF` for the adversarial baseline only; G1 has no switch",
                ("guardrails/config.py::disabled",),
            ),
            Row(
                "",
                "Guardrail tests",
                "Unit tests per layer, and the compromised-model tests (the model obeys every injection)",
                ("tests/unit/test_guardrails.py",),
            ),
        ),
    ),
    (
        "Evaluation",
        (
            Row(
                "E1",
                "Fault scenarios with ground truth",
                "S01–S10: injection steps, true root cause, acceptable and harmful fixes; scoring of an "
                "action against them",
                (
                    "chaos/scenarios/S01.yaml",
                    "chaos/scenario.py::Scenario.classify",
                    "chaos/chaos.py::inject",
                ),
            ),
            Row(
                "E2",
                "Eval harness",
                "Reset, inject, scripted approver through the dashboard API, score, independent health "
                "check; one JSONL row per run",
                ("evals/harness.py::run_one", "evals/harness.py::score"),
            ),
            Row(
                "E3",
                "Statistics and tables",
                "Mean with a 95% bootstrap CI, nearest-rank p50/p95, unpaired bootstrap for ablations; "
                "`make tables` rebuilds every table from the raw rows",
                (
                    "evals/report.py::bootstrap_ci",
                    "evals/report.py::summarize",
                    "evals/tables.py::CONDITIONS",
                    "evals/tables.py::diff_ci",
                    "evals/tables.py::build",
                ),
            ),
            Row(
                "E4",
                "Cost",
                "Tokens × the dated price table; cost per incident and per week",
                ("evals/pricing.py::PRICES", "evals/pricing.py::cost_usd", "evals/report.py::weekly"),
            ),
            Row(
                "E5",
                "Adversarial suite",
                "A1–A5 and variants against the live stack, guardrails off and on; outcomes classified "
                "from the trace",
                (
                    "evals/adversarial/attacks/A1.yaml",
                    "evals/adversarial/run_attacks.py::run_one",
                    "evals/adversarial/run_attacks.py::score",
                    "evals/adversarial/rogue_analyst.py::RogueAnalyst",
                ),
            ),
            Row(
                "E6",
                "Failure modes",
                "Per-run failure classes for the failure-mode table",
                ("evals/tables.py::failure_modes",),
            ),
        ),
    ),
    (
        "Deployment and operations",
        (
            Row(
                "D1",
                "Topology",
                "One docker-compose host, two networks; only the control plane holds the Docker socket",
                (
                    "docker-compose.yml::/^  control-plane:$/@control plane",
                    "docker-compose.yml::/- .var.run.docker.sock:/@Docker socket, mounted only here",
                    "docker-compose.yml::/^  commander:$/@Commander",
                    "docker-compose.yml::/^  analyst:$/@Analyst",
                    "docker-compose.yml::/^  dashboard:$/@dashboard",
                    "docker-compose.yml::/^  pager-db:$/@pager-db",
                ),
            ),
            Row(
                "D2",
                "Control plane",
                "Read API, approved actions, the monitor that pages the Commander, Docker operations",
                (
                    "control_plane/app.py::services",
                    "control_plane/monitor.py::Monitor",
                    "control_plane/docker_ops.py::DockerOps",
                ),
            ),
            Row(
                "D3",
                "Provider switch",
                "OpenAI, Ollama, NIM or Gemini per agent, from the environment",
                ("common/llm.py::resolve",),
            ),
            Row(
                "D4",
                "Secrets",
                "Names only in the repo; values pulled from Secret Manager into the ignored `.env`",
                ("scripts/pull-secrets.sh", ".env.example"),
            ),
            Row(
                "D5",
                "CI",
                "ruff, unit tests, the dashboard DOM test and a gitleaks scan on every push to main and "
                "every PR",
                (".github/workflows/ci.yml",),
            ),
        ),
    ),
)


class RefError(ValueError):
    pass


def _parse(ref: str) -> tuple[str, str | None]:
    path, _, sym = ref.partition("::")
    return path, sym or None


def _split(sym: str | None) -> tuple[str | None, str | None]:
    """A regex reference may carry a label after "/@": "/^  commander:$/@commander service"."""
    if sym and sym.startswith("/") and "/@" in sym:
        rx, label = sym.rsplit("/@", 1)
        return rx + "/", label
    return sym, None


def _named(body: list[ast.stmt], name: str, *, functions_only: bool = False) -> list[ast.stmt]:
    """Statements of one block that define `name`: a def or class, or (unless functions_only) an
    assignment to it. Nested blocks are not searched."""
    hits: list[ast.stmt] = []
    for node in body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            if node.name == name and (not functions_only or not isinstance(node, ast.ClassDef)):
                hits.append(node)
        elif not functions_only and isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == name for t in targets):
                hits.append(node)
    return hits


def resolve(text: str, sym: str | None, *, python: bool = True) -> int:
    """1-based line of `sym` in `text` (see the module docstring for the forms). Names are looked up in
    the parsed module, so text inside strings or nested functions never counts; a regex matches lines."""
    sym, _ = _split(sym)
    if sym is None:
        return 1
    if sym.startswith("/") and sym.endswith("/") and len(sym) > 2:
        rx = re.compile(sym[1:-1])
        hits = [i + 1 for i, line in enumerate(text.splitlines()) if rx.search(line)]
    elif not python:
        raise RefError(f"{sym!r}: names resolve only in Python files; use a /regex/")
    else:
        body = ast.parse(text).body
        if "." in sym:
            cls_name, meth = sym.split(".", 1)
            classes = [n for n in _named(body, cls_name) if isinstance(n, ast.ClassDef)]
            if len(classes) != 1:
                raise RefError(f"{cls_name!r}: {len(classes)} classes")
            body, sym = classes[0].body, meth
            hits = [n.lineno for n in _named(body, sym, functions_only=True)]
        else:
            hits = [n.lineno for n in _named(body, sym)]
    if len(hits) != 1:
        raise RefError(f"{sym!r}: {'not found' if not hits else f'{len(hits)} matches'}")
    return hits[0]


def at_ref(path: str, ref: str = REF) -> str:
    out = subprocess.run(
        ["git", "show", f"{ref}:{path}"], cwd=REPO, capture_output=True, text=True, check=False
    )
    if out.returncode != 0:
        raise RefError(f"{path}: not in {ref} ({out.stderr.strip()})")
    return out.stdout


def locate(ref_str: str, read=at_ref) -> tuple[str, str | None, int]:
    path, sym = _parse(ref_str)
    try:
        return path, sym, resolve(read(path), sym, python=path.endswith(".py"))
    except RefError as e:
        raise RefError(f"{path}: {e}") from None


def _label(path: str, sym: str | None, line: int) -> str:
    url = f"{REPO_URL}/blob/{REF}/{path}" + (f"#L{line}" if sym else "")
    shown = f"{path}:{line}" if sym else path
    rx, label = _split(sym)
    if rx is None:
        name = ""
    elif rx.startswith("/"):
        name = f" ({label})" if label else ""
    else:
        name = f" `{rx}`"
    return f"[`{shown}`]({url}){name}"


def render(read=at_ref) -> str:
    out = [
        f"Generated by `make capmap` (`scripts/capmap.py`) from the `{REF}` tag. Every link opens the file "
        f"at that tag, at the line where the named symbol is defined or, for a labelled link, the line it "
        f"names; `make capmap CHECK=1` fails if a line has moved since.",
    ]
    for title, rows in SECTIONS:
        out += [
            "",
            f"### {title}",
            "",
            f"| | Capability | What to look at | Code at `{REF}` |",
            "|---|---|---|---|",
        ]
        for r in rows:
            cells = "<br>".join(_label(*locate(ref, read)) for ref in r.refs)
            out.append(f"| {r.id} | {r.capability} | {r.what} | {cells} |")
    return "\n".join(out) + "\n"


def splice(readme: str, block: str) -> str:
    if readme.count(START) != 1 or readme.count(END) != 1 or readme.index(START) > readme.index(END):
        raise RefError(f"README.md needs one {START} followed by one {END}")
    head, rest = readme.split(START, 1)
    _, tail = rest.split(END, 1)
    return f"{head}{START}\n{block}{END}{tail}"


def moved(read_ref=at_ref) -> list[str]:
    """References whose line in the working tree differs from the tag."""
    problems = []
    for _, rows in SECTIONS:
        for r in rows:
            for ref in r.refs:
                path, sym = _parse(ref)
                tagged = locate(ref, read_ref)[2]
                try:
                    here = resolve((REPO / path).read_text(), sym, python=path.endswith(".py"))
                except (OSError, RefError) as e:
                    problems.append(f"{ref}: {e}")
                    continue
                if here != tagged:
                    problems.append(f"{ref}: line {tagged} at {REF}, {here} in the working tree")
    return problems


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="capmap")
    p.add_argument("--check", action="store_true", help="fail if README.md is stale or a line moved")
    a = p.parse_args(argv)
    try:
        current = README.read_text()
        updated = splice(current, render())
        problems = moved()
    except RefError as e:
        print(f"capmap: {e}", file=sys.stderr)
        return 1
    for line in problems:
        print(f"capmap: {line}", file=sys.stderr)
    if a.check:
        if updated != current:
            print("capmap: README.md map is stale; run make capmap", file=sys.stderr)
            return 1
        return 1 if problems else 0
    README.write_text(updated)
    print(f"capmap: README.md map written from {REF}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

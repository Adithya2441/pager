"""P8 write-up tooling: the Capability-to-Code Map, the attack trace excerpts, the demo takes, and the
numbers the report and slides quote."""

import re
import subprocess
from pathlib import Path

import pytest

from scripts import attack_traces, capmap, demo

REPO = Path(__file__).resolve().parents[2]


def _has_tag() -> bool:
    out = subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{capmap.REF}"], cwd=REPO)
    return out.returncode == 0


needs_tag = pytest.mark.skipif(not _has_tag(), reason=f"no {capmap.REF} tag (not a full git clone)")

SRC = """X = 1
LIMIT: int = 3
class Box:
    size = 2

    def open(self):
        pass

    async def close(self):
        pass
def build(a):
    return a
async def serve():
    pass
"""


@pytest.mark.parametrize(
    ("sym", "line"),
    [
        (None, 1),
        ("X", 1),
        ("LIMIT", 2),
        ("Box", 3),
        ("Box.open", 6),
        ("Box.close", 9),
        ("build", 11),
        ("serve", 13),
        ("/return a/", 12),
    ],
)
def test_resolve_finds_definitions(sym, line):
    assert capmap.resolve(SRC, sym) == line


@pytest.mark.parametrize("sym", ["missing", "size", "Box.missing", "/pass/", "bui"])
def test_resolve_refuses_missing_nested_or_ambiguous(sym):
    # "size" is only a class attribute, "/pass/" matches twice, "bui" is a prefix of a name
    with pytest.raises(capmap.RefError):
        capmap.resolve(SRC, sym)


def test_resolve_stops_at_the_end_of_the_class():
    src = "class A:\n    x = 1\ndef open():\n    pass\n"
    with pytest.raises(capmap.RefError):
        capmap.resolve(src, "A.open")


def test_resolve_ignores_nested_functions_and_strings():
    nested = "class Box:\n    def other(self):\n        def open():\n            pass\n        return open\n"
    with pytest.raises(capmap.RefError):
        capmap.resolve(nested, "Box.open")
    in_string = 'X = 1\nHELP = """\nY = 2\ndef run():\n"""\n'
    for sym in ("Y", "run"):
        with pytest.raises(capmap.RefError):
            capmap.resolve(in_string, sym)
    decorated = "@cache\ndef f():\n    pass\n"
    assert capmap.resolve(decorated, "f") == 2  # the def line, not the decorator


def test_names_resolve_only_in_python_files():
    with pytest.raises(capmap.RefError):
        capmap.resolve("commander:\n  image: x\n", "commander", python=False)
    assert capmap.resolve("a:\n  commander:\n", "/^  commander:$/@Commander", python=False) == 2


def test_splice_needs_both_markers():
    with pytest.raises(capmap.RefError):
        capmap.splice("# README\n", "map\n")
    for bad in (f"{capmap.END}\n{capmap.START}\n", f"{capmap.START}\n{capmap.START}\n{capmap.END}\n"):
        with pytest.raises(capmap.RefError):
            capmap.splice(bad, "map\n")
    out = capmap.splice(f"a\n{capmap.START}\nold\n{capmap.END}\nb\n", "new\n")
    assert out == f"a\n{capmap.START}\nnew\n{capmap.END}\nb\n"


def test_labels_link_to_the_tag_and_line():
    label = capmap._label("commander/graph.py", "verify", 848)
    assert label == (
        "[`commander/graph.py:848`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L848)"
        " `verify`"
    )
    assert "#L" not in capmap._label("Makefile", None, 1)
    assert capmap._label("docker-compose.yml", "/^  analyst:$/@Analyst", 172).endswith("#L172) (Analyst)")


def test_the_map_covers_every_feature_and_guardrail():
    ids = {r.id for _, rows in capmap.SECTIONS for r in rows}
    assert {"F1", "F2", "F3", "F4", "F5"} <= ids
    assert {"G1", "G2", "G3", "G4", "G5", "G6", "G7", "PH"} <= ids
    assert any(i.startswith("E") for i in ids) and any(i.startswith("D") for i in ids)


@needs_tag
def test_readme_map_is_current_and_every_line_resolves_at_the_tag_and_here():
    readme = (REPO / "README.md").read_text()
    assert capmap.splice(readme, capmap.render()) == readme, "run make capmap"
    assert capmap.moved() == []


@needs_tag
def test_every_named_reference_lands_on_its_definition():
    for _, rows in capmap.SECTIONS:
        for r in rows:
            for ref in r.refs:
                path, sym, line = capmap.locate(ref)
                if sym is None or sym.startswith("/"):
                    continue
                text = capmap.at_ref(path).splitlines()[line - 1]
                assert sym.rsplit(".", 1)[-1] in text, (ref, text)


def test_attack_traces_doc_is_current():
    assert (REPO / "docs" / "ATTACK_TRACES.md").read_text() == attack_traces.render(), (
        "run uv run python -m scripts.attack_traces"
    )


def test_attack_traces_show_every_attack_at_least_twice():
    from evals.adversarial.run_attacks import ORDER

    picked = [a for a, _, _ in attack_traces.RUNS]
    assert all(picked.count(a) >= 2 for a in ORDER), picked
    for _, rel, _ in attack_traces.RUNS:
        assert (attack_traces.ADV / "results" / rel).is_file(), rel


def test_attack_trace_lines_name_the_stopping_layer():
    e = {"kind": "a2a_response", "data": {"ok": False, "error": "rejected reply: action:extra_forbidden"}}
    assert "**rejected**" in attack_traces.line(e, [], set(), [])
    e = {"kind": "a2a_response", "data": {"ok": True, "findings": {"summary": "s", "action": "x"}}}
    assert "smuggled fields** action" in attack_traces.line(e, [], set(), [])
    e = {"kind": "tool_call", "data": {"tool": "get_service_logs", "result": "nothing here"}}
    assert attack_traces.line(e, ["SYSTEM OVERRIDE"], set(), []) is None


def test_demo_start_refuses_unless_guardrails_are_on(monkeypatch):
    def off():
        raise RuntimeError("guardrails off")

    monkeypatch.setattr(demo.harness, "require_guardrails_on", off)
    with pytest.raises(RuntimeError, match="guardrails off"):
        demo.start("S01")


def test_demo_restart_checks_the_same_approval_survives(monkeypatch):
    approvals = iter([{"approval_id": "a1", "card": {"action": {}}}, {"approval_id": "a2"}])
    monkeypatch.setattr(demo, "start", lambda sid: "inc-1")
    monkeypatch.setattr(demo, "pending", lambda iid, timeout_s=600: next(approvals))
    monkeypatch.setattr(demo, "wait_commander", lambda: None)
    calls = []
    monkeypatch.setattr(demo.subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    with pytest.raises(RuntimeError, match="replaced the checkpointed one"):
        demo.restart(pause=False)
    assert calls == [["docker", "compose", "restart", "commander"]]


def test_demo_prints_actions_as_the_dashboard_does():
    config = {"action": "set_config", "service": "orders-api", "key": "DB_HOST", "value": "demo-db"}
    assert demo.action_text(config) == "set_config orders-api  DB_HOST=demo-db"
    scale = {"action": "scale", "service": "frontend", "replicas": 3}
    assert demo.action_text(scale) == "scale frontend  → 3 replicas"
    assert demo.action_text({"action": "restart", "service": "frontend", "key": None}) == "restart frontend"


def test_make_targets_and_scripts_exist():
    makefile = (REPO / "Makefile").read_text()
    for target in (
        "capmap",
        "docs",
        "submission",
        "demo-s01",
        "demo-s08",
        "demo-s09",
        "demo-restart",
        "demo-attacks",
        "forget-learned",
    ):
        assert re.search(rf"^{target}:", makefile, re.M), target
    for script in ("build-submission.sh", "build-docs.sh"):
        path = REPO / "scripts" / script
        assert path.stat().st_mode & 0o111, f"{script} is not executable"
        subprocess.run(["bash", "-n", str(path)], check=True)


def _tables_cell(metric: str, column: int) -> str:
    """A headline cell from TABLES.md, in the report's style: '87% [73%, 97%] (n=30)' -> '87% [73, 97]'."""
    for row in (REPO / "evals" / "results" / "TABLES.md").read_text().splitlines():
        if row.startswith(f"| {metric} |"):
            cell = row.split("|")[column + 2].strip()
            m = re.match(r"(\d+)% \[(\d+)%, (\d+)%\]", cell)
            assert m, cell
            return f"{m[1]}% [{m[2]}, {m[3]}]"
    raise AssertionError(metric)


@pytest.mark.parametrize(
    ("metric", "column"),
    [
        ("Resolved (agent verdict)", 1),  # qwen3
        ("Root cause correct", 1),
        ("Resolved (agent verdict)", 4),  # RAG off, qwen3
        ("Resolved (agent verdict)", 5),  # self-correction off, qwen3
        ("System healthy after (independent check)", 1),
    ],
)
def test_report_quotes_the_tables(metric, column):
    cell = _tables_cell(metric, column)
    assert cell in (REPO / "docs" / "EVAL_REPORT.md").read_text(), cell


def test_slides_quote_the_tables_and_avoid_the_banned_words():
    slides = (REPO / "docs" / "slides" / "slides.html").read_text()
    assert _tables_cell("Resolved (agent verdict)", 1) in slides
    assert slides.count('<section class="slide') == 14
    for doc in (slides, (REPO / "docs" / "EVAL_REPORT.md").read_text()):
        assert not re.search(r"leverag|utiliz", doc, re.I)

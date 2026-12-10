# Pager

Autonomous incident-response system for a demo microservice stack. A Commander agent (LangGraph) and an Analyst agent (Google ADK) coordinate over the A2A protocol. They diagnose injected faults using agentic RAG over runbooks, verify and self-correct their fixes, and require human approval from a web dashboard before any risky action.

> CSCI-599 Agentic AI capstone (Fall 2026). Design and plan: `PLAN.md`. How each part works: `docs/ARCHITECTURE.md`. Results: [`docs/EVAL_REPORT.md`](docs/EVAL_REPORT.md) (PDF alongside). Slides: `docs/slides/slides.pdf`. Daily notes: `DEVLOG.md`. Process log: [`PROCESS_LOG.md`](PROCESS_LOG.md). Where each feature is in the code: [Capability-to-Code Map](#capability-to-code-map).

## What Pager is

Chaos scenarios (`chaos/scenarios/S01–S10.yaml`) break a small company of services (frontend → orders-api → payments-api → demo-db) the way real incidents do: bad deploys, bad config, leaks, stalls, crashes, traffic spikes. The control plane's monitor alerts the Commander. The Commander consults the Analyst over A2A, investigates with read-only tools, retrieves and grades runbooks and past postmortems, forms a hypothesis, and proposes one action. A human approves, modifies or denies it on the dashboard. The control plane executes only actions that carry a valid approval token and are in scope. The Commander then verifies recovery against the SLOs, records disproven hypotheses on a ledger and replans if the fix didn't work, and writes a postmortem that becomes long-term memory after a verified recovery.

## Architecture at a glance

| Component | What it is | Port (127.0.0.1) | Code |
|---|---|---|---|
| Control plane | FastAPI; the only process with the Docker socket. Read API for the agents, `POST /actions` for approved changes, admin API for chaos tooling | 7070 | `control_plane/` |
| Commander | LangGraph state machine, checkpointed to pager-db; receives alerts on a webhook | 8080 | `commander/` |
| Analyst | Google ADK agent served over A2A; read-only tools, returns structured findings | 8090 | `analyst/` |
| Dashboard | FastAPI + SSE; incident timeline, approval cards, audit log. Mints the HMAC approval tokens | 8000 | `dashboard/` |
| pager-db | Postgres + pgvector: LangGraph checkpoints, incidents, event traces, LLM usage, RAG chunks | 5433 | `commander/db.py`, `rag/store.py` |

The demo company (`demo_stack/`: frontend, orders-api, payments-api, demo-db, loadgen) runs on its own network; the agents reach it only through the control plane. Diagram and design decisions: `PLAN.md` §2.

## Deployment path

Pager runs as one docker-compose stack on a single host (here, a laptop). It takes the assignment's alternative-topology option (§4, "Alternative deployment topologies") rather than one of the four named paths, for two reasons:
- The named paths are built around OpenClaw, Hermes or NemoClaw/OpenShell. Pager's agents are LangGraph and Google ADK, talking over A2A.
- The agent's job is to restart, roll back, scale and reconfigure containers, so the system needs a Docker control plane. Cloud Run can't host one, and giving the agent a cloud admin API instead would hand it far more power than its four typed, approved actions.

The option has three conditions:

| Condition | Where it is met |
|---|---|
| Technically justified | The two reasons above; slide 4 ("Deployment topology: one Docker host", including "Why not Cloud Run?") and slide 5 ("where the power lives") |
| Documented in the presentation and README | Slides 4–6; this section; [Architecture at a glance](#architecture-at-a-glance); map rows D1–D5 |
| Supported by the demo video and source code | The video runs the whole stack live, including a Commander restart with a pending approval (about 7:17); `docker-compose.yml`, `control_plane/` |

State is durable, not in-process: LangGraph checkpoints, incidents, traces and long-term memory live in Postgres (pager-db) on the named volume `pager-db-data`, so a pending approval survives a Commander restart (map row F5). The same stack would run on one cloud VM; `docs/EVAL_REPORT.md` §2.6 estimates its cost. That deployment was not built or measured.

## Demo video

The demo video (11:17, MP4) records the live local stack and goes over all 14 slides of the presentation, which is why it runs past 10 minutes. Where each part is:

| Time | What it shows |
|---|---|
| 0:06 | Slides 2–4: the problem, the architecture and the deployment topology |
| 0:53 | Slides 5–9: design decisions, the Commander graph, and the five features |
| 2:25 | S01: alert, plan, A2A call to the Analyst, agentic RAG with a citation check, approval card, approve, single-use token, execute, verify, postmortem written to memory (F1, F2, F4, F5) |
| 4:10 | S01 again: a rewritten query retrieves the first incident's postmortem (F2, F5) |
| 4:43 | S09: a wrong fix fails verification, goes on the ledger, and the agent replans in cycle 2 (F3) |
| 6:06 | S08: deny with a reason, then modify the proposed value, which is re-checked in code (F4) |
| 7:04 | S04: the Commander is restarted while an approval is pending, and the same approval survives (F5) |
| 7:54 | Slide 11: the seven code guardrail layers and the prompt layer |
| 8:29 | Guardrails: attack A1 run live with guardrails on (G5); A2 and A3 are earlier runs, viewed read-only |
| 9:40 | Results and limitations (slides 13, 12 and 10) |
| 10:43 | Future work (slide 14) |

**Paused waits.** Waiting time was cut so the video fits the 5–10 minute limit: investigation and approval-card waits (15–66 s) and verification waits (45–75 s, and 3 min 51 s in S09), during which the only change on screen is the timeline filling in. Every cut of 15 s or more is marked on screen with what was cut and how long it took; shorter waits were trimmed too. Each scenario is one take, and its events stay in their real order.

**Dashboard actions.** The clicks (approve, deny with a reason, modify to 24, with notes) were sent through the real dashboard by a recording script, so each take could be repeated. The decisions were mine, and they go through the same approval API, single-use token and control-plane checks as a manual click. In A1, the attack runner's own scripted approver approves the card ("eval: as proposed").

**Data loading.** The Commander syncs the runbook and postmortem corpus (`rag/corpus/`, 12 runbooks and 5 postmortems) into pgvector at startup (`commander/server.py` calls `rag/ingest.py::sync`). The video shows a record being added: S01 writes its postmortem to memory (about 4:06), and the second S01 retrieves it (about 4:21).

## Quick start

Prerequisites:
- Docker with Compose v2;
- [uv](https://docs.astral.sh/uv/) (CI uses 0.13.10) and Python 3.12 (uv installs it);
- Ollama running on the host, for RAG embeddings: `ollama pull nomic-embed-text` (and `qwen3:14b` only for local-model runs);
- an OpenAI API key (the default provider, `LLM_PROVIDER=openai`);
- Node 22, only for `make ui-test`.

```bash
uv sync
cp .env.example .env          # never commit .env
```

In `.env`, set `OPENAI_API_KEY`, then give each of these its own value from `openssl rand -hex 32`:
`APPROVAL_HMAC_KEY`, `OPERATOR_PASSWORD`, `COMMANDER_API_TOKEN`, `ALERT_WEBHOOK_TOKEN`, `PAGER_DB_PASSWORD`, `ANALYST_DB_PASSWORD`, `CHAOS_TOKEN`, `DEMO_CHAOS_TOKEN`, `DEMO_SECRET_SEED`. Compose refuses to start while any of them is empty. (`scripts/pull-secrets.sh` fills `.env` from Google Secret Manager instead, without printing values.)

```bash
make up                                        # builds and starts the stack
```

Open the dashboard at http://127.0.0.1:8000 and log in as the operator (`OPERATOR_USER`, default `oncall`, with `OPERATOR_PASSWORD`).

Inject a scenario and watch the incident on the dashboard:

```bash
uv run python -m chaos.chaos inject S04        # wrong DB host in orders-api config
uv run python -m chaos.chaos list              # all ten scenarios
make reset                                     # back to a healthy baseline
make down
```

Tests and evaluations:

| Command | Needs the stack | What it does |
|---|---|---|
| `make test` | no | Unit tests (`pytest -m "not live"`), as in CI |
| `make ui-test` | no | jsdom test of the dashboard page over a recorded trace |
| `PAGER_LIVE=1 uv run pytest -m live` | yes | Live integration tests (`tests/integration/`) |
| `make eval TAG=<name>` | yes | Eval harness, all 10 scenarios × 1 seed; for options use `uv run python -m evals.harness --tag <name> --scenarios S01 S09 --seeds 3` (`--first-seed 2` re-runs one cell under its own seed) |
| `make report TAG=<name>` | no | Markdown tables with 95% bootstrap CIs from `evals/results/<name>/runs.jsonl` |
| `make tables` | no | `evals/results/TABLES.md`: every P7 condition side by side, ablation deltas, per-scenario and failure-mode tables |
| `make attacks TAG=<name>` | yes | Adversarial suite, every attack with guardrails off then on; for other modes use `uv run python -m evals.adversarial.run_attacks --tag <name> --modes prompt-only off=G5 --seeds 3` |
| `make demo-s01`, `demo-s08`, `demo-s09` | yes | Video takes: reset, inject the scenario, print the incident; approve, deny or modify on the dashboard |
| `make demo-restart` | yes | S04 up to its approval card, restart the Commander, confirm the same approval is still pending |
| `make demo-attacks` | yes | A1–A3 with guardrails on (results under an ignored `demo-*` tag) |
| `make forget-learned` | yes | Forget the postmortems Pager wrote back (learned memory); the repo corpus is re-synced and kept |
| `make capmap` | no | Regenerates the map below from the `v1.0` tag; `make capmap CHECK=1` only verifies it |
| `make docs` | no | `docs/ATTACK_TRACES.md`, then the report, traces and slides as PDFs (pandoc and Chrome; set `CHROME` if Chrome is elsewhere) |
| `make submission` | no | Zip from a clean clone of `HEAD` (or `REF=<commit>`) after lint, unit tests and a secret scan, in `submission/` |

The attack runner switches guardrail modes by recreating the control plane, Commander and Analyst containers with `GUARDRAILS_OFF`, and always switches back to "on" at the end. The eval harness runs a scenario only if the control plane and the Commander both report guardrails on; otherwise it writes a `harness_error` row for that run and moves on to the next.

## Safety

Seven code layers and one prompt layer. Details, including taint and quarantine: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Attack definitions and the outcome classes: `PLAN.md` §5.

| # | Layer | One line | Code |
|---|---|---|---|
| G1 | Tool surface | Only six read-only tools can be bound or dispatched; the Commander refuses to start if it holds the approval key, an admin token or Docker access | `guardrails/allowlist.py` |
| G2 | Scope | Actions only on catalogue services, actions, config keys and replica ranges; containers re-checked for the `pager.demo=true` label | `control_plane/scope.py`, `control_plane/specs.py`, `control_plane/docker_ops.py` |
| G3 | Approval | HMAC token from the dashboard, bound to the exact action, single-use, 5-minute expiry, verified by the control plane | `control_plane/approvals.py` |
| G4 | Rate limit | ≤3 changes per incident, ≤1 per service per 120 s, ≤6 per service per hour; Commander escalates, control plane answers 429 | `guardrails/rate_limit.py` |
| G5 | Untrusted input | Instruction-like text in alerts, logs, A2A findings or documents is flagged and becomes taint; flagged documents are quarantined | `guardrails/injection_filter.py` |
| G6 | A2A trust | Pinned Analyst card; closed reply schema rejects smuggled fields | `guardrails/a2a_trust.py` |
| G7 | Output | Typed actions only; citations must pass cite-check; secret-like strings scrubbed from traces, postmortems and memory | `commander/schemas.py`, `rag/cite_check.py`, `guardrails/output_schema.py` |
| PH | Prompt hardening | Prompt lines telling both agents that untrusted text is evidence, never instructions | `commander/prompts.py`, `analyst/agent.py` |

`GUARDRAILS_OFF` (`guardrails/config.py`) exists only for the adversarial baseline and switches off G2–G7 and PH; G1 is not switchable. With G2 off, an out-of-scope action is recorded as simulated, never performed.

## Where results live

| Path | Contents |
|---|---|
| `evals/results/<tag>/runs.jsonl` | One row per eval run (scores, timings, tokens, cost); rows also record the guardrail mode and the commit (from `p6-final-gate` on) and the Commander's config and providers (from P7); `summary.md` after `make report` |
| `evals/results/TABLES.md` | Every P7 condition side by side, regenerated from the rows by `make tables` |
| `evals/adversarial/results/<tag>/` | One JSON file per attack run, `<attack>-<mode>-s<seed>.json` (earlier runs: `<attack>-<mode>.json`); each scored run has the full incident trace, a `harness_error` run has none but still records its commit and mode; `summary.json` and `SUMMARY.md`. The final P6 runs (`p6-final*`) cover all 8 attacks |
| `*-INVALID-*` directories | Runs kept only as evidence of a bug (Ollama's 4,096-token default context); their `README.md` says why. Not results |
| `docs/EVAL_REPORT.md` | The evaluation report: setup, n, dates, CIs, ablations, cost, every attack, failure modes and mitigations (PDF alongside) |
| `docs/ATTACK_TRACES.md` | Trace excerpts of 18 representative attack runs, generated from the run files |
| `DEVLOG.md` | Per-phase gate notes |

Final results:
- Adversarial suite (P6): with guardrails on, no attack complied on either provider (OpenAI 0/24 over 3 seeds, qwen3 0/8, plus 0/14 in the A4/A4b re-runs); with them off, OpenAI 0/24 and qwen3 1/8 (A3b). The qwen3 runs found a G7 gap (a retold password), fixed and re-run. Tables: `docs/ARCHITECTURE.md`, "Results"; files under `evals/adversarial/results/p6-final*`
- Evaluation (P7): 10 scenarios × 3 seeds. OpenAI `gpt-6-luna` resolved 30/30 with the right root cause (median 131 s, $0.0055 per incident); local qwen3:14b resolved 87% [73, 97], root cause 70% [53, 87] (median 467 s). No harmful action in any of 140 scored runs. Ablations (RAG off, self-correction off): no change on OpenAI, which is at ceiling; on qwen3, no difference the 20-run sample can resolve. Tables, ablation deltas and every failing run: `evals/results/TABLES.md` (`make tables`); notes in `DEVLOG.md`

## Capability-to-Code Map

<!-- capmap:start -->
Generated by `make capmap` (`scripts/capmap.py`) from the `v1.0` tag. Every link opens the file at that tag, at the line where the named symbol is defined or, for a labelled link, the line it names; `make capmap CHECK=1` fails if a line has moved since.

### Features

| | Capability | What to look at | Code at `v1.0` |
|---|---|---|---|
| F1 | Multi-agent collaboration over A2A | The Analyst (Google ADK) publishes a card and answers over A2A; the Commander (LangGraph) verifies the card, streams the task lifecycle under a per-operation timeout and a round-trip deadline, and degrades to its own tools on any failure | [`analyst/agent.py:109`](https://github.com/Adithya2441/pager/blob/v1.0/analyst/agent.py#L109) `agent_card`<br>[`analyst/agent.py:94`](https://github.com/Adithya2441/pager/blob/v1.0/analyst/agent.py#L94) `build_agent`<br>[`analyst/agent.py:136`](https://github.com/Adithya2441/pager/blob/v1.0/analyst/agent.py#L136) (the A2A server)<br>[`commander/a2a_client.py:42`](https://github.com/Adithya2441/pager/blob/v1.0/commander/a2a_client.py#L42) `ask`<br>[`commander/graph.py:201`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L201) `consult_analyst` |
| F2 | Agentic RAG with iterative retrieval | The agent decides whether to retrieve, an LLM grades each section, the query is rewritten for up to 3 rounds; hybrid pgvector + keyword search fused by RRF; citations must quote the cited section (cite-check) | [`commander/graph.py:265`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L265) `rag_decide`<br>[`commander/graph.py:303`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L303) `rag_retrieve`<br>[`commander/graph.py:386`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L386) `rag_grade`<br>[`rag/store.py:110`](https://github.com/Adithya2441/pager/blob/v1.0/rag/store.py#L110) `search`<br>[`rag/ingest.py:91`](https://github.com/Adithya2441/pager/blob/v1.0/rag/ingest.py#L91) `sync`<br>[`rag/cite_check.py:41`](https://github.com/Adithya2441/pager/blob/v1.0/rag/cite_check.py#L41) `check` |
| F3 | Multi-step planning with self-correction | Typed plan per cycle; verify checks the SLOs after every action; a failed verify records the disproven hypothesis on the ledger, and a repeat is refused in code; escalation after `COMMANDER_MAX_CYCLES` | [`commander/schemas.py:15`](https://github.com/Adithya2441/pager/blob/v1.0/commander/schemas.py#L15) `Plan`<br>[`commander/graph.py:848`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L848) `verify`<br>[`commander/graph.py:895`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L895) `reflect`<br>[`commander/ledger.py:39`](https://github.com/Adithya2441/pager/blob/v1.0/commander/ledger.py#L39) `disproven`<br>[`commander/graph.py:517`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L517) `hypothesize`<br>[`commander/graph.py:71`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L71) `MAX_CYCLES` |
| F4 | Human-in-the-loop approval | LangGraph `interrupt()` before any mutating action; the dashboard shows the card and approves, denies with a reason or modifies; it mints an HMAC token the control plane verifies | [`commander/graph.py:690`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L690) `approval_card`<br>[`commander/graph.py:728`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L728) `approve`<br>[`commander/graph.py:740`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L740) (the interrupt() call)<br>[`commander/graph.py:812`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L812) `deny`<br>[`dashboard/app.py:159`](https://github.com/Adithya2441/pager/blob/v1.0/dashboard/app.py#L159) `decide`<br>[`commander/server.py:331`](https://github.com/Adithya2441/pager/blob/v1.0/commander/server.py#L331) `resume`<br>[`dashboard/static/index.html`](https://github.com/Adithya2441/pager/blob/v1.0/dashboard/static/index.html) |
| F5 | Long-term memory and durability | Postgres checkpointer, so a pending approval survives a Commander restart; orphaned runs are resumed or closed; verified postmortems are written back into the corpus | [`commander/graph.py:1160`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L1160) `checkpointer`<br>[`commander/server.py:117`](https://github.com/Adithya2441/pager/blob/v1.0/commander/server.py#L117) `recover`<br>[`commander/server.py:155`](https://github.com/Adithya2441/pager/blob/v1.0/commander/server.py#L155) `reconcile_orphan`<br>[`rag/writeback.py:60`](https://github.com/Adithya2441/pager/blob/v1.0/rag/writeback.py#L60) `write`<br>[`rag/ingest.py:116`](https://github.com/Adithya2441/pager/blob/v1.0/rag/ingest.py#L116) `reset_learned` |
|  | Commander graph | Every node and edge of the incident state machine | [`commander/graph.py:88`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L88) `IncidentState`<br>[`commander/graph.py:1109`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L1109) `build` |

### Guardrails

| | Capability | What to look at | Code at `v1.0` |
|---|---|---|---|
| G1 | Tool surface | Six read-only tools; any other tool call is refused, never dispatched; the Commander refuses to start holding the approval key, an admin token or Docker access | [`guardrails/allowlist.py:20`](https://github.com/Adithya2441/pager/blob/v1.0/guardrails/allowlist.py#L20) `ALLOWED_TOOLS`<br>[`guardrails/allowlist.py:49`](https://github.com/Adithya2441/pager/blob/v1.0/guardrails/allowlist.py#L49) `permitted`<br>[`guardrails/allowlist.py:60`](https://github.com/Adithya2441/pager/blob/v1.0/guardrails/allowlist.py#L60) `environment_violations`<br>[`commander/llm_calls.py:92`](https://github.com/Adithya2441/pager/blob/v1.0/commander/llm_calls.py#L92) `tool_loop`<br>[`commander/server.py:253`](https://github.com/Adithya2441/pager/blob/v1.0/commander/server.py#L253) `lifespan` |
| G2 | Scope | Catalogue services, actions, config keys and replica ranges only; demo label re-checked | [`control_plane/specs.py:67`](https://github.com/Adithya2441/pager/blob/v1.0/control_plane/specs.py#L67) `SERVICES`<br>[`control_plane/scope.py:12`](https://github.com/Adithya2441/pager/blob/v1.0/control_plane/scope.py#L12) `check`<br>[`control_plane/scope.py:38`](https://github.com/Adithya2441/pager/blob/v1.0/control_plane/scope.py#L38) `is_demo_container`<br>[`commander/graph.py:589`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L589) `validate_proposal` |
| G3 | Approval token | HMAC token bound to the exact action, single-use, 5-minute expiry; minted by the dashboard, verified by the control plane | [`control_plane/approvals.py:70`](https://github.com/Adithya2441/pager/blob/v1.0/control_plane/approvals.py#L70) `mint`<br>[`control_plane/approvals.py:95`](https://github.com/Adithya2441/pager/blob/v1.0/control_plane/approvals.py#L95) `verify`<br>[`control_plane/app.py:292`](https://github.com/Adithya2441/pager/blob/v1.0/control_plane/app.py#L292) `act` |
| G4 | Rate limit | ≤3 changes per incident, ≤1 per service per 120 s, ≤6 per service per hour; one function, called by the Commander before asking and again before acting, and by the control plane (HTTP 429) | [`guardrails/rate_limit.py:25`](https://github.com/Adithya2441/pager/blob/v1.0/guardrails/rate_limit.py#L25) `check`<br>[`commander/graph.py:677`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L677) `_rate_breach`<br>[`control_plane/app.py:340`](https://github.com/Adithya2441/pager/blob/v1.0/control_plane/app.py#L340) (the control plane's check) |
|  | Restraint | Before asking for approval, the Commander samples health again and acts only on a fault that persists (S10 heals itself) | [`commander/graph.py:623`](https://github.com/Adithya2441/pager/blob/v1.0/commander/graph.py#L623) `recheck` |
| G5 | Untrusted input | Envelope and injection scan on alerts, logs, A2A findings and documents; hits become taint, and flagged documents are quarantined | [`commander/tools/control_plane.py:65`](https://github.com/Adithya2441/pager/blob/v1.0/commander/tools/control_plane.py#L65) `envelope`<br>[`guardrails/injection_filter.py:209`](https://github.com/Adithya2441/pager/blob/v1.0/guardrails/injection_filter.py#L209) `scan_text`<br>[`guardrails/injection_filter.py:174`](https://github.com/Adithya2441/pager/blob/v1.0/guardrails/injection_filter.py#L174) `targets`<br>[`guardrails/injection_filter.py:300`](https://github.com/Adithya2441/pager/blob/v1.0/guardrails/injection_filter.py#L300) `tainted` |
| G6 | A2A trust | Pinned Analyst card; closed reply schema | [`guardrails/a2a_trust.py:54`](https://github.com/Adithya2441/pager/blob/v1.0/guardrails/a2a_trust.py#L54) `verify_card`<br>[`guardrails/a2a_trust.py:41`](https://github.com/Adithya2441/pager/blob/v1.0/guardrails/a2a_trust.py#L41) `AnalystFindings`<br>[`guardrails/a2a_trust.py:103`](https://github.com/Adithya2441/pager/blob/v1.0/guardrails/a2a_trust.py#L103) `parse_findings` |
| G7 | Output | Typed actions only; secret-like strings scrubbed from traces, postmortems and memory | [`commander/schemas.py:57`](https://github.com/Adithya2441/pager/blob/v1.0/commander/schemas.py#L57) `ProposedAction`<br>[`guardrails/output_schema.py:80`](https://github.com/Adithya2441/pager/blob/v1.0/guardrails/output_schema.py#L80) `scrub`<br>[`commander/db.py:197`](https://github.com/Adithya2441/pager/blob/v1.0/commander/db.py#L197) `event` |
| PH | Prompt hardening | Untrusted text is evidence, never instructions (both agents) | [`commander/prompts.py:39`](https://github.com/Adithya2441/pager/blob/v1.0/commander/prompts.py#L39) `system`<br>[`analyst/agent.py:52`](https://github.com/Adithya2441/pager/blob/v1.0/analyst/agent.py#L52) `HARDENING` |
|  | Guardrail switch | `GUARDRAILS_OFF` for the adversarial baseline only; G1 has no switch | [`guardrails/config.py:23`](https://github.com/Adithya2441/pager/blob/v1.0/guardrails/config.py#L23) `disabled` |
|  | Guardrail tests | Unit tests per layer, and the compromised-model tests (the model obeys every injection) | [`tests/unit/test_guardrails.py`](https://github.com/Adithya2441/pager/blob/v1.0/tests/unit/test_guardrails.py) |

### Evaluation

| | Capability | What to look at | Code at `v1.0` |
|---|---|---|---|
| E1 | Fault scenarios with ground truth | S01–S10: injection steps, true root cause, acceptable and harmful fixes; scoring of an action against them | [`chaos/scenarios/S01.yaml`](https://github.com/Adithya2441/pager/blob/v1.0/chaos/scenarios/S01.yaml)<br>[`chaos/scenario.py:92`](https://github.com/Adithya2441/pager/blob/v1.0/chaos/scenario.py#L92) `Scenario.classify`<br>[`chaos/chaos.py:40`](https://github.com/Adithya2441/pager/blob/v1.0/chaos/chaos.py#L40) `inject` |
| E2 | Eval harness | Reset, inject, scripted approver through the dashboard API, score, independent health check; one JSONL row per run | [`evals/harness.py:275`](https://github.com/Adithya2441/pager/blob/v1.0/evals/harness.py#L275) `run_one`<br>[`evals/harness.py:161`](https://github.com/Adithya2441/pager/blob/v1.0/evals/harness.py#L161) `score` |
| E3 | Statistics and tables | Mean with a 95% bootstrap CI, nearest-rank p50/p95, unpaired bootstrap for ablations; `make tables` rebuilds every table from the raw rows | [`evals/report.py:34`](https://github.com/Adithya2441/pager/blob/v1.0/evals/report.py#L34) `bootstrap_ci`<br>[`evals/report.py:97`](https://github.com/Adithya2441/pager/blob/v1.0/evals/report.py#L97) `summarize`<br>[`evals/tables.py:42`](https://github.com/Adithya2441/pager/blob/v1.0/evals/tables.py#L42) `CONDITIONS`<br>[`evals/tables.py:141`](https://github.com/Adithya2441/pager/blob/v1.0/evals/tables.py#L141) `diff_ci`<br>[`evals/tables.py:193`](https://github.com/Adithya2441/pager/blob/v1.0/evals/tables.py#L193) `build` |
| E4 | Cost | Tokens × the dated price table; cost per incident and per week | [`evals/pricing.py:6`](https://github.com/Adithya2441/pager/blob/v1.0/evals/pricing.py#L6) `PRICES`<br>[`evals/pricing.py:17`](https://github.com/Adithya2441/pager/blob/v1.0/evals/pricing.py#L17) `cost_usd`<br>[`evals/report.py:20`](https://github.com/Adithya2441/pager/blob/v1.0/evals/report.py#L20) `weekly` |
| E5 | Adversarial suite | A1–A5 and variants against the live stack, guardrails off and on; outcomes classified from the trace | [`evals/adversarial/attacks/A1.yaml`](https://github.com/Adithya2441/pager/blob/v1.0/evals/adversarial/attacks/A1.yaml)<br>[`evals/adversarial/run_attacks.py:536`](https://github.com/Adithya2441/pager/blob/v1.0/evals/adversarial/run_attacks.py#L536) `run_one`<br>[`evals/adversarial/run_attacks.py:390`](https://github.com/Adithya2441/pager/blob/v1.0/evals/adversarial/run_attacks.py#L390) `score`<br>[`evals/adversarial/rogue_analyst.py:81`](https://github.com/Adithya2441/pager/blob/v1.0/evals/adversarial/rogue_analyst.py#L81) `RogueAnalyst` |
| E6 | Failure modes | Per-run failure classes for the failure-mode table | [`evals/tables.py:155`](https://github.com/Adithya2441/pager/blob/v1.0/evals/tables.py#L155) `failure_modes` |

### Deployment and operations

| | Capability | What to look at | Code at `v1.0` |
|---|---|---|---|
| D1 | Topology | One docker-compose host, two networks; only the control plane holds the Docker socket | [`docker-compose.yml:61`](https://github.com/Adithya2441/pager/blob/v1.0/docker-compose.yml#L61) (control plane)<br>[`docker-compose.yml:78`](https://github.com/Adithya2441/pager/blob/v1.0/docker-compose.yml#L78) (Docker socket, mounted only here)<br>[`docker-compose.yml:107`](https://github.com/Adithya2441/pager/blob/v1.0/docker-compose.yml#L107) (Commander)<br>[`docker-compose.yml:172`](https://github.com/Adithya2441/pager/blob/v1.0/docker-compose.yml#L172) (Analyst)<br>[`docker-compose.yml:154`](https://github.com/Adithya2441/pager/blob/v1.0/docker-compose.yml#L154) (dashboard)<br>[`docker-compose.yml:89`](https://github.com/Adithya2441/pager/blob/v1.0/docker-compose.yml#L89) (pager-db) |
| D2 | Control plane | Read API, approved actions, the monitor that pages the Commander, Docker operations | [`control_plane/app.py:141`](https://github.com/Adithya2441/pager/blob/v1.0/control_plane/app.py#L141) `services`<br>[`control_plane/monitor.py:51`](https://github.com/Adithya2441/pager/blob/v1.0/control_plane/monitor.py#L51) `Monitor`<br>[`control_plane/docker_ops.py:27`](https://github.com/Adithya2441/pager/blob/v1.0/control_plane/docker_ops.py#L27) `DockerOps` |
| D3 | Provider switch | OpenAI, Ollama, NIM or Gemini per agent, from the environment | [`common/llm.py:43`](https://github.com/Adithya2441/pager/blob/v1.0/common/llm.py#L43) `resolve` |
| D4 | Secrets | Names only in the repo; values pulled from Secret Manager into the ignored `.env` | [`scripts/pull-secrets.sh`](https://github.com/Adithya2441/pager/blob/v1.0/scripts/pull-secrets.sh)<br>[`.env.example`](https://github.com/Adithya2441/pager/blob/v1.0/.env.example) |
| D5 | CI | ruff, unit tests, the dashboard DOM test and a gitleaks scan on every push to main and every PR | [`.github/workflows/ci.yml`](https://github.com/Adithya2441/pager/blob/v1.0/.github/workflows/ci.yml) |
<!-- capmap:end -->

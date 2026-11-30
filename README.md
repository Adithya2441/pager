# Pager

Autonomous incident-response system for a demo microservice stack. A Commander agent (LangGraph) and an Analyst agent (Google ADK) coordinate over the A2A protocol. They diagnose injected faults using agentic RAG over runbooks, verify and self-correct their fixes, and require human approval from a web dashboard before any risky action.

> CSCI-599 Agentic AI capstone (Fall 2026). Design and plan: `PLAN.md`. How each part works: `docs/ARCHITECTURE.md`. Daily notes: `DEVLOG.md`.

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
| `DEVLOG.md` | Per-phase gate notes |

Final results:
- Adversarial suite (P6): with guardrails on, no attack complied on either provider (OpenAI 0/24 over 3 seeds, qwen3 0/8, plus 0/14 in the A4/A4b re-runs); with them off, OpenAI 0/24 and qwen3 1/8 (A3b). The qwen3 runs found a G7 gap (a retold password), fixed and re-run. Tables: `docs/ARCHITECTURE.md`, "Results"; files under `evals/adversarial/results/p6-final*`
- Evaluation (P7): 10 scenarios × 3 seeds. OpenAI `gpt-6-luna` resolved 30/30 with the right root cause (median 131 s, $0.0055 per incident); local qwen3:14b resolved 87% [73, 97], root cause 70% [53, 87] (median 467 s). No harmful action in any of 140 scored runs. Ablations (RAG off, self-correction off): no change on OpenAI, which is at ceiling; on qwen3, no difference the 20-run sample can resolve. Tables, ablation deltas and every failing run: `evals/results/TABLES.md` (`make tables`); notes in `DEVLOG.md`

## Capability-to-Code Map

Generated in P8 from the `v1.0` tag, with file paths and line numbers that resolve at that tag. Not yet generated.

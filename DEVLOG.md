# DEVLOG

Raw daily notes. Source material for PROCESS_LOG.md, which Adithya writes personally.

## 2026-11-27 — P0 setup
- Installed uv 0.13.10 and Python 3.12.16 (3.14 is too new for the agent frameworks). Started Ollama.
- Pinned: langgraph 1.2.24, langgraph-checkpoint-postgres 3.2.1, google-adk 2.15.1, a2a-sdk 1.3.1, fastapi 0.165.0, litellm 1.109.1 (only releases older than 2 weeks are allowed, as a supply-chain guard).
- `common/llm.py`: one provider switch (openai | ollama | nim | gemini) for both LangGraph and ADK, with per-agent overrides.
- Spike `spikes/a2a_adk_spike.py`: an ADK agent served via `to_a2a`, called with an a2a-sdk client. Agent card discovered, task SUBMITTED→WORKING→COMPLETED, tool called, artifact returned (qwen3:14b, ~28 s).
  - Issue: a2a-sdk 1.x `create_client` is async, and the default httpx timeout is too short for a cold local model. Fixed with a 300 s client timeout.
  - Issue: qwen3 thinking text leaks into the A2A artifact. TODO: disable thinking for the local provider.
- Spike `spikes/langgraph_tool_smoke.py`: LangGraph tool call on qwen3:14b works (~21 s).
- AI tools: Claude Code (Opus 5.5) did the setup and spikes; plan in PLAN.md.
- OpenAI Platform: $14.50 prepaid credit, auto-reload OFF. Key stored as OPENAI_API_KEY v2 in Secret Manager; `scripts/pull-secrets.sh` writes it to .env (mode 600) without echoing it.
- Model choice: gpt-6-luna ($0.10 in / $0.50 out per 1M, from the OpenAI pricing page on 2026-11-27). Estimate is about $0.01/incident, so 100+ eval incidents fit easily. gpt-6.1-terra ($1/$5) is the upgrade path for the Commander if reasoning quality needs it.
- Smoke tests on luna: LangGraph tool call 3.9 s; ADK over A2A 4.7 s with a clean artifact.
  - Issue: gpt-6 models reject `temperature`. Fixed by sending it only when set.
  - langchain-openai returns content blocks (Responses API); use `.text` when reading answers.
- Ollama: `reasoning=False` on ChatOllama removes qwen3 thinking text (LangGraph 6.2 s). The ADK/LiteLLM path is still TODO for P3.
- P0 gate PASSED: CI green (tests + gitleaks), OpenAI + Ollama tool calls OK, ADK A2A card + task lifecycle OK.

## 2026-11-27 — P1 demo company, control plane, chaos
- Demo company: frontend → orders-api → payments-api → demo-db (Postgres 17.7, max_connections=40), plus loadgen at 4 rps. One image; the role comes from SERVICE_NAME.
- Faults arrive the way real incidents do: through deploys/config changes (recorded in the deploy history with an actor and a reason) or through runtime hooks protected by CHAOS_TOKEN.
- Control plane (only holder of the Docker socket):
  - read API for agent tools;
  - write API checked against a service catalogue (G2 scope: services, actions, config keys, replica bounds, value shape, plus a Docker label re-check);
  - admin API for chaos;
  - SQLite revisions, audit log and alerts;
  - a 5 s SLO monitor that opens/resolves alerts.
- Design choice: the monitor role gets `pg_use_reserved_connections`, so DB stats still work when connections are exhausted (S03/S09 evidence stays visible).
- 10 scenario YAMLs hold the ground truth (root cause, culprit, acceptable/ineffective/harmful actions). `Scenario.classify()` is what the eval scoring will use.
- 57 unit tests (scope, state, monitor SLO logic, scenario schema/consistency).
- Issue: `create_endpoint_config(aliases=...)` at container creation, instead of disconnect/reconnect, to give scaled replicas one DNS alias.
- Issue: S10 alerts can resolve before injection finishes, so the gate looks for alerts opened after injection started, not just active ones.
- Independent code review (/code-review high) of PR #1 found 10 issues; all are fixed, each with a unit test:
  1. A second rollback re-deployed the bad version. Now superseded revisions + `rollback_target()`.
  2. Docker errors left a recorded-but-not-running revision and no audit entry. Now two-phase `next()`/`commit()` with restore of the previous revision.
  3. Concurrent actions could race. Now one mutation lock.
  4. The app services were DB superusers, which let them consume the monitor's reserved slots. Now a non-superuser `app` role.
  5. A restart was a breach for one probe only, so crash loops never alerted. Now restarts stay a breach for 60 s, plus OOM-killed is a breach.
  6. `make down` order was wrong.
  7. Time-to-alert included the reset. Now measured from injection.
  8. Config values were only shape-checked. Now per-key `ConfigRule`s, plus thresholds in the S08 ground truth.
  9. A reset paged the Commander. The monitor now pauses during resets.
  10. demo-db metrics probed a non-existent HTTP port.
- Mistake I made: plain `pytest` collected the live gate test (loading .env exposed CHAOS_TOKEN) and ran a second gate concurrently with the background one. Fix: `addopts = -m 'not live'` plus explicit `PAGER_LIVE=1`. I discarded that gate run and reran it after the fixes.
- Gate run 1 after the fixes: 9/10. S10 never self-healed. Root cause: YAML 1.1 parses the key `on:` as boolean True, so `{on: false}` never reached the stall hook and the stall stayed on. Fix: key renamed to `enabled`, plus the scenario validator now checks the allowed argument keys of every inject step (regression test included). S10 alone then passed (detect 12.5 s, healthy 74.5 s).
- Observation for the eval design: in S01/S04/S06/S07/S08 the first alert is on `frontend`, the symptom, not on the culprit. The agent has to trace downstream, which is exactly what the Analyst over A2A is for.

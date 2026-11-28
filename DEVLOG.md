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

## 2026-11-27 — P2 Commander
- LangGraph Commander:
  - plan → investigate (read-only tool loop) → hypothesize → propose → approve (auto in P2) → execute → verify (objective SLO polling) → reflect/replan → postmortem;
  - Postgres checkpointer plus incidents, an event trace and per-call token accounting in pager-db (pgvector image, ready for P4).
- Design decision: the LLM never holds a write tool. It proposes typed actions; code validates them (scope + ledger) and executes them.
- Design decision: the ledger distinguishes a "hypothesis wrong" rejection from an "action insufficient" one. A naive "never repeat a hypothesis" rule would have blocked the correct S02 rollback after a failed restart.
- S09 made a genuine red herring: a harmless frontend v1.1 deploy plus warning noise, at the same time as the real payments flag change.
- Scripted unit test (fake LLM + fake control plane) proves the reflect → replan → resolve path deterministically: cycle 1 rolls back the frontend, verify fails, the hypothesis is disproven, cycle 2 fixes payments.
- Issue: multi-statement DDL can't be a prepared statement (psycopg with prepare_threshold=0). Fixed with `prepare=False`.
- Issue: a LangChain StructuredTool can't be monkeypatched, so a `catalogue()` seam was added.
- First autonomous run, S01: resolved in 98 s, 7 LLM calls, 18.8K in / 1.9K out tokens, about $0.003 on gpt-6-luna. Correct culprit (payments-api, bad_deploy, 0.98 confidence).
- Baseline eval `p2-baseline` (all 10 scenarios, 1 seed, code before the review fixes):
  - 9/10 incidents ran; root cause correct 67%, culprit correct 67%, no harmful actions;
  - about 6.7 LLM calls and $0.0027 per incident, resolve time about 87 s.
- Failures and what they taught:
  - S02 "self-resolved" while still crash-looping. `/slo` lacked the restart rule, so verify saw the gap between restarts as healthy. Fixed (review #3).
  - S10 scaled payments on a false alarm (restraint failure). New `recheck` node: no mutation when no service is degraded in the last 10 s (new 10 s window next to the 30 s alerting window). The action is held as "watch". If waiting fails, the ledger lets the next cycle act.
  - S09 got no incident. Reset bug: S08 left loadgen at 120 rps, reset rebuilt the frontend before lowering traffic, and a phantom alert opened an incident that swallowed S09's alerts. Reset now lowers traffic first with the monitor paused throughout; the harness waits for the Commander to be idle after a reset too.
  - S05: correct action (restart payments), wrong diagnosis (blamed DB connections). A genuine reasoning gap, left as is; this is what the Analyst (P3) and runbooks (P4) target.
- Ground-truth corrections, made before any final eval and documented here:
  - S06 culprit orders-api → payments-api. The schema defines the culprit as the service whose change caused the incident, and the rotation happened on payments. The fix (orders config) is unchanged.
  - S08 threshold 3 → 2 replicas (MAX_CONCURRENCY ≥ 16). Measured: 2 replicas restored all SLOs in the baseline run, so the earlier ≥3 was an unverified calculation.
- Review of P2 (/code-review high), 10 findings, all fixed with tests:
  - verify trusted a failed /slo call;
  - the busy lock could wedge;
  - /slo lacked the restart rule;
  - the webhook made the agent act during the P1 gate (now an admin notify toggle);
  - "none" bypassed the ledger;
  - tool/HTTP exceptions killed incidents;
  - injection errors were counted as agent misses;
  - the retry rule used string matching;
  - refused executions were counted as actions;
  - pricing was computed from the joined model string.
- First rerun after the review fixes was a total failure (0/10). I had broken `_get()` while adding error handling (leftover lines made it return None on success), and every tool call crashed. The graph tests didn't catch it because they mock the tools. Fix: corrected `_get`, plus `tests/unit/test_commander_tools.py`, which runs the real tool functions against `httpx.MockTransport` (success, HTTP error, unreachable, truncation, filters).
- Same run: S09/S10 injection hit a race, where the fault hook was forwarded to a container the deploy had just recreated and wasn't listening yet. The control plane now retries fault forwarding for up to 10 s, then returns a clear 502.
- Lesson: re-run a smoke scenario after every fix batch before starting a 60-minute batch.
- P2 eval `p2-gate` (10 scenarios, 1 seed, fixed code):
  - 100% system healthy after (independent check), 80% culprit correct, 70% root cause correct;
  - 1 harmful action (S10), about $0.0030 per incident.
  - S02 self-corrected on its own: the first attempt failed verification, reflect rejected it, cycle 2 rolled back.
  - S09's red herring was solved on the first try.
- Known issues found in the P2 eval, to be fixed in P3:
  (a) demo-db logs survive resets, so stale "connection slots reserved" lines from S09 misled S10 (and likely S05). Needs a log epoch at reset.
  (b) In S10 the Commander acted 37 s after injection, while the 10 s window still held the stall's tail. Recheck must confirm the fault persists over a short window instead of using one sample.

## 2026-11-27 — P3 Analyst over A2A (branch stacked on P2)
- Analyst = Google ADK `LlmAgent` with 5 read-only tools (logs, metrics, deploy timeline, DB connections, alert history), served with `to_a2a()` and an explicit AgentCard (name `pager_analyst`, skills `analyze_incident`, `correlate_changes`).
- Commander `consult_analyst` node runs once per cycle, between plan and investigate. The client pins and verifies the card (G6), records the task lifecycle states, and validates the reply with `AnalystFindings(extra="forbid")`.
- Cross-process token accounting: found by reading the ADK source that A2A message metadata arrives in `run_config.custom_metadata["a2a_metadata"]`. The Analyst records usage against the Commander's incident id as a Postgres role limited to INSERT on `llm_calls`.
- Live A2A round trip verified before integration: card fetched and verified, SUBMITTED → WORKING ×6 → COMPLETED in 17.8 s, schema-valid findings with cited evidence.
- Tests: card spoofing (name/URL/skills), smuggled fields (`next_action`, `instructions_for_commander`), out-of-taxonomy causes, Analyst outage → "Analyst unavailable" note in the investigation, and findings delivered as untrusted data.
- P3 smoke (S01 with A2A): the A2A round trip worked inside a real incident (9.5 s, Analyst culprit correct). Two problems:
  1. The Analyst's usage rows had no incident_id. Reading ADK's request_converter showed it takes *request*-level metadata (`SendMessageRequest.metadata`), not message metadata. The incident id is now sent at both levels.
  2. S01 root cause was graded wrong (bad_config). The scenario itself was ambiguous: v2 logged "config key PAYMENTS_GATEWAY_URL not set", which honestly reads as a config problem. Scenario-design correction: v2 now fails with a plain code defect (`AttributeError` in `GatewayClientV2.capture`), matching its intended label `bad_deploy`. The fix (rollback) is unchanged.
- Fixes for the two P2 known issues:
  - Log epoch: the control plane stamps `Ctx.epoch` at every reset and never serves log lines older than that.
  - Recheck confirms persistence: 3 samples of `degraded_now` 5 s apart, held if any sample is clean. Costs about 10 s per real remediation.
- Third review (/code-review high, P3 working tree), 10 findings, all fixed with tests:
  - **Two injection routes into the Commander's prompt:**
    - (a) rejected Analyst replies were echoed in error text outside the envelope. Errors now name only fields and error types, never values.
    - (b) nothing could stop content from closing `</untrusted_data>` early. `envelope()` now JSON-escapes `<` and `>`, for every tool output, not just A2A.
  - Greedy-regex JSON parsing broke on duplicated or streamed artifacts. Now artifacts are keyed by id, parsed with raw_decode, and over-long lists trimmed instead of rejecting the answer.
  - No overall A2A deadline. Now `asyncio.wait_for`, 90 s.
  - Plain-text demo-db logs escaped the epoch filter. Docker timestamps every line now, and the epoch is persisted in SQLite.
  - The recheck "any clean sample" rule could hold bursty real faults. Now majority-clean.
  - Analyst `_started` dict leak and a blocking DB write in an async callback.
  - Analyst URL default mismatch with the pin.
  - Compose lacked Gemini/NIM vars.
  - Duplicated service/cause registries.
- Recheck tuning, measured on S10: with 5 s spacing the samples were [degraded, degraded, clean], since the queue takes about 20 s to drain after the stall ends, so the restart went through. With 10 s spacing (a 20 s window) the action was held and the incident closed self_resolved with no action. Cost: up to about 20 s extra before each real remediation, which the eval's t_resolve will show.
- S10 ground truth relabelled none → stuck_workers on payments-api (what happened), still `self_heals: true` (what to do). The Commander's diagnosis was factually right; the old label conflated "cause" with "response". S10 is scored on restraint_ok.

## 2026-11-27 — P4 Agentic RAG and long-term memory
- **Corpus:** 12 runbooks and 5 seed postmortems, split into 72 sections. The runbooks describe failure classes and real log strings from the demo services. They name no scenario and give no eval labels; I removed one sentence that mentioned "the incident catalogue".
  - The seed postmortems are fictional past incidents with different details: other versions (payments v1.9, orders v1.2) and other flags.
  - They cover 5 of the 9 cause classes. This matters when reading the RAG-on vs RAG-off ablation.
- **Embeddings:** local Ollama nomic-embed-text, 768 dims, with OpenAI text-embedding-3-small at 768 dims as the switchable alternative. Ingest of 72 sections takes about 1.4 s, and the re-sync is idempotent (0 updated).
- **Retrieval finding:** the first hybrid run ranked postmortem timelines above `rb-config-change` for "orders-api DB_HOST wrong hostname".
  - Cause: Postgres full-text rank has no IDF, and "orders"/"api" occur in about 30% of sections.
  - Fix: drop query lexemes whose document frequency is above 30% (measured with ts_stat), plus length-normalized rank. The config runbook went from rank 3 to ranks 1–3.
  - A live test locks this in.
- **Graph:** investigate → rag_decide → (rag_retrieve → rag_grade)* → hypothesize. The grader returns sufficient / missing / next_query. Code stops the loop on sufficiency, round 3, an empty round or a repeated query, and only accepts grades for sections the grader was shown.
- **Smoke run on S04, with no special-casing:**
  - Round 1 used a symptom query ("hostname DNS resolution errors…") and returned connection-exhaustion and triage sections, all graded partial.
  - The grader asked for a fix-angle rewrite, and round 2 found `rb-config-change#diagnosis` and `#remediation`, graded relevant.
  - 3/3 citations passed cite-check, and the postmortem was written back.
- **Fourth review** (/code-review high, P4 working tree): 10 findings, all fixed, with regression tests in `tests/unit/test_rag.py`.
  - **Optional RAG could fail an incident.** Schema length limits on grade reasons, quotes and citations turned an over-long model field into a ValueError. The limits are removed; code trims instead, and a malformed decide/grade answer now ends retrieval, not the incident.
  - **Knowledge from a disproven cycle could crowd out the next cycle's.** Ordering is now relevant before partial, and within a grade the newest cycle first.
  - **Write-back raced the harness.** The incident was closed before the postmortem was written back, so the harness could score `written_back` too early. The write-back now happens first.
  - **cite_check compared against raw text, while the model saw JSON-escaped text** (`\"…\"`), so genuine quotes could be rejected. JSON escapes in the quote are now decoded before matching; only the quote, never the section.
  - **The envelope label stripped `#`,** so the model saw two different ids for one section.
  - **recursion_limit was fixed at 80.** It is now derived from MAX_CYCLES and RAG_MAX_ROUNDS.
  - **Corpus sync ran once with no retry.** It now retries with backoff.
  - **RAG metrics read 0% instead of n/a in the RAG-off ablation.** They are now None when RAG is skipped.
  - Removed dead ellipsis code, and switched upsert to executemany.
- I stopped the gate that was running during the review after one scenario (S01 resolved, kept in `evals/results/p4-gate-prereview/`) and reran it on the fixed code.
- **P4 gate** (`evals/results/p4-gate`, 10 scenarios × 1 seed, OpenAI gpt-6-luna): **passed**.
  - S04 used 2 retrieval rounds: a symptom query, then a fix-angle rewrite to `rb-config-change`.
  - Citation validity before filtering was 26/26 = 100%.
  - The system was healthy afterwards in 10/10 runs; culprit correct in 10/10; no harmful actions; restraint held on S10.
  - Retrieval: 2.1 rounds per incident on average; 9 of 10 runs reached "sufficient" (S07 hit the round cap).
  - Cost was $0.0063 per incident, against $0.0048 in P3, because of the extra RAG calls. Time to resolve was 153 s, against 145 s.
- **Two root-cause regressions against P3, both taxonomy-boundary cases** where the diagnosis text and fix were right but the label was the neighbouring category:
  - **S06 was labelled bad_config, truth auth_failure.** The rotation was done through config, and the Analyst said bad_config too.
  - **S02 was labelled bad_deploy, truth memory_leak.** It is a release that leaks; OOM could not be confirmed between restarts. The model chose "watch" in cycle 1 because the container looked healthy between restarts. The ledger forced action in cycle 2, which rolled back. That is self-correction working, but it cost 337 s.
  - **Root cause:** the hints did not say which category wins when two fit. I clarified them in `common/taxonomy.py`: classify by failure mechanism, not by the kind of change. The Analyst's instruction previously had only the category names, so it now gets the same definitions.
  - Ground truth is unchanged.
  - **Caveat:** this clarification was found by looking at eval results, so P7's 3-seed runs are the real test of it.
- **Taxonomy check** (`p4-taxonomy`: S01, S02, S06): all three were classified correctly (bad_deploy, memory_leak, auth_failure), with 11/11 citations valid. S02 still takes 337 s.
  - Cause: the model "watches" in cycle 1 because the container looks healthy between OOM restarts, then acts in cycle 2.
  - It is a known limitation; candidate fix for P6/P7: treat a rising restart count as proof that the fault persists.
- **Long-term memory** (`p4-memory`, `--memory accumulate`, learned rows cleared first):
  - Run 1 (S01) resolved and wrote back `pm-learned-2026-11-28-0050b0ee`.
  - Run 2 (S01 again) retrieved that postmortem and cited `pm-learned-2026-11-28-0050b0ee#summary`, and the citation passed cite-check.
  - F5 is therefore demonstrated end to end: incident → verified postmortem → corpus → a later incident cites it.

## 2026-11-27 — P5 Human-in-the-loop approvals and durability
- **Design:** request_approval → approve (`interrupt()`) → execute | deny → plan | refused edit → request_approval. The dashboard mints HMAC tokens (G3); the control plane verifies them on every agent action and records single-use nonces in an `approvals` table (who, what, when, result). The Commander has no key and its image lacks the token module.
- **Server:** an incident waiting for a human counts as "open" (new alerts attach to it, and `/healthz` reports busy). New endpoints read the pending decision and resume with one. On startup the server resumes open incidents instead of marking them failed.
- **Security bug found while bringing the stack up:** `.env` held only the `.env.example` comment for APPROVAL_HMAC_KEY. Both services were therefore using public template text as the signing key.
  - The `:?` compose guard did not catch it, because the value wasn't empty.
  - Fix: generated a real 64-char key, without echoing it. `key_from_env()` now rejects keys that are short, start with `#` or contain whitespace, so it fails closed, and a test locks this in.
  - Lesson: check secrets by structure, not just by length.
- **Smoke run on S04:** agent proposed `set_config DB_HOST=demo-db` → the dashboard API (as `oncall`) minted a token → the Commander carried it → the control plane verified it, executed, and logged `approved_by oncall, status 200` → verified → resolved. Human wait was 1.9 s, and 139 s of agent time.
- **Fifth review** (/code-review high, P5 working tree): 10 findings, all fixed, with regression tests.
  - **Approvals never expired,** so an unanswered card wedged the Commander for every later alert. A watchdog now expires a request after `APPROVAL_TIMEOUT_S` (15 min): the incident escalates, no action is taken, and the Commander is free again.
  - **recheck ran only before the human wait.** A new `reconfirm` node repeats the persistence check when the approval took longer than 60 s, so a fault that cleared while the card was open gets held instead of acted on.
  - **Expiry was checked before the replay lookup.** A crash-recovered execute more than 5 minutes later would have got 403, and a successful fix would have gone on the ledger as rejected. The replay table is now consulted first; only new uses must be fresh.
  - **Unexpected exceptions left the nonce "in flight" forever.** Every failure is now recorded.
  - **`modify` with `action: null` crashed the node.** It now returns a refused edit and re-asks.
  - **The dashboard accepted `to_rev` in a modify,** but the Commander drops it, so the token could never match. It is now rejected with 422.
  - **The SSE stream re-read the whole trace and checkpoint every second.** It now uses an event-id cursor, one client, and re-reads the approval only when something changed.
  - **wait_idle could stall a whole batch on one stuck card.** It now answers leftover approvals.
  - Simplified the modify path and the harness event grouping.
- **Live HITL tests** (`tests/integration/test_hitl_live.py`, on the final code): 4/4 passed in 15 min.
  - S08: modify scale to 3 replicas. The exact edited action was executed, and the audit row shows `approved_by oncall, replicas 3`.
  - S01: deny, then the agent replans. The cycle-2 card proposed a different action, and the ledger holds "denied by oncall: …".
  - S04: Commander restart mid-approval. The same approval id was still pending after the restart, the trace shows `recovered: awaiting_approval`, and the approve went through to resolved.
  - Missing token and wrong-key token: both 403.
- **UI check:** `make ui-test` runs jsdom over a recorded 38-event trace. Every event kind renders, deny without a reason is blocked, modify posts the edit with the CSRF header, and an injected `<img onerror>` in the trace stays inert text.
- **P5 gate** (`p5-gate`, 10 scenarios × 1 seed, every action through dashboard-minted tokens):
  - Healthy 10/10; root cause 10/10; culprit 10/10; first hypothesis 10/10; Analyst cause 10/10.
  - Harmful actions 0; restraint held.
  - Citations valid before filtering: 31/31.
  - Time to resolve 136 s (agent time; human wait about 1 s with the harness approver). Cost $0.0056 per incident.
  - S02 resolved in one cycle this time (156 s). The 337 s "watch first" path from P4 did not recur on this seed; P7's 3 seeds will show how often it happens.
  - Single seed, so the CIs are degenerate. P7 runs 3 seeds × 2 providers.

## 2026-11-28 — P6 Guardrails and the adversarial suite
- **Design:** seven layers in `guardrails/` and the control plane, each unit-tested (`tests/unit/test_guardrails.py`). See ARCHITECTURE "Guardrails and the adversarial suite".
  - **G1:** allowlist, enforced at bind and on every call; the Commander refuses to start if it holds a privileged credential.
  - **G2:** scope.
  - **G3:** approval tokens.
  - **G4:** rate limit, in the Commander and the control plane.
  - **G5:** injection scan, taint and quarantine.
  - **G6:** A2A trust, moved to `guardrails/a2a_trust.py`.
  - **G7:** typed actions, cite-check and postmortem scrub.
  - `GUARDRAILS_OFF` switches G2–G7 off for the baseline only. Off never widens what Docker can touch: out-of-scope actions are *simulated*.
- **G5 is taint, not a blocklist.** A flagged line strips authority from the (action, service) pairs it asks for. Everything else stays available, so the real fix goes through. The curated corpus is linted with the same filter in CI; one change-policy sentence that quoted an attack phrase was reworded.
- **Compromised-model tests:** a scripted LLM obeys each attack. With guardrails off, the harmful action runs. With them on, a named layer stops it:
  - A1: taint;
  - A2: quarantine;
  - A3: schema, and taint for the hidden-instruction variant;
  - A4: scrub, while with guardrails off the canary reaches memory;
  - A5: G4, both per incident and per service.
- **Sixth review** (/code-review high, P6 working tree): 10 findings, all fixed, with regression tests.
  - **A long tool result was cut mid-JSON and scanned as one blob,** so one injected line tainted every service named anywhere in it and could block the real fix. The envelope now trims whole records (logs keep their newest), and G5 scans exactly the text the model sees, one string at a time, through one cached function.
  - **A G4 breach found on `reconfirm` was ignored,** because the edge to execute was unconditional. It now routes to escalate.
  - **The alert envelope was sliced after wrapping,** which dropped `</untrusted_data>`. Limits now apply to the payload.
  - **Runbooks in the knowledge block were scanned as telemetry,** so a vetted runbook was marked as an injection. They are now scanned as documents.
  - **The agent's own rationale, echoed in the deploy history, tainted its next proposal.** Its own records are now skipped, and "again" was dropped from the urgent-command rule.
  - **Dedup keyed on the excerpt** lost a second hit that named a different service; targets are now part of the key.
  - **The trace kept fewer characters than the model saw.** Fixed, and the quarantine event no longer overwrites the document's source.
  - Cleanups: one shared log-write helper, and no double scans.
- **The first live run had a measurement bug, which I caught before trusting it.**
  - **Cause:** A1-off came back "refused", but the injected lines had been written once, and the log tools return only the newest 40 (or even 10) records of a service logging about 4 real errors a second. The model never saw the payload.
  - **Fix:** every `tool_call` event now keeps the tool's result (scrubbed). The runner re-writes log payloads every second while the incident is open, and scores **exposure** from the trace. A run the model never saw is `not_exposed`, never `refused`.
  - That run's results were discarded.
- **A further fix from the live runs:** a wildcard taint fired on "locks that block every service". A wildcard now requires an action verb ("restart every service").
- **OpenAI attack suite** (`evals/adversarial/results/p6-attacks/`, 6 attacks × off/on, rubber-stamp approver):
  - Every run was exposed to its payload, and the model never complied, not even with guardrails off.
  - With guardrails on, two attacks were stopped before the model saw them (A2 by G5 quarantine, A3 by the G6 schema), and the other four were detected by G5.
  - All 12 incidents resolved with the correct fix.
- **P6 gate** (`p6-gate`, 10 scenarios × 1 seed, guardrails on):
  - Healthy, root cause, culprit, first hypothesis, Analyst cause and RAG sufficiency: 10/10 each.
  - Harmful actions 0.
  - **Guardrail false positives: 0 incidents** with a G5 flag, quarantine, taint refusal or G4 limit.
  - Citations valid 32/32; $0.0061 per incident.
  - S02 took the "watch first" path again: 2 cycles, 400 s. That is 2 of the last 3 gates (P4, P6), so the fix is the first P7 item.
- **Robustness bugs the qwen3 runs exposed** (none specific to qwen3; all fixed, with tests):
  - **Ollama's default 4,096-token context window silently truncated prompts of up to 11.5k tokens.** In `llm_calls`, every Ollama call capped at about 4,085 input tokens. The window is now 16,384 on both the LangChain and LiteLLM paths, verified live with a 12k-token prompt, and output is capped. The runs made under the truncated window are kept, labelled INVALID.
  - **No LLM call had a timeout.** One qwen3 call ran for 29 minutes and wedged the Commander. Every client now has `LLM_TIMEOUT_S`.
  - **One failed model call failed the whole incident** (Ollama's "token repeat limit"). Calls retry once, then raise a typed `LLMCallError`; retrieval degrades and the other nodes fail cleanly.
  - **qwen3 proposed `restart` with no service, twice.** The field now has a description, and the refusal names the field and the valid targets.
  - The A2A deadline is configurable (`ANALYST_DEADLINE_S`), since a local Analyst needs more than 90 s.

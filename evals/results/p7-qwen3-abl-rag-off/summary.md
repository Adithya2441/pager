# Eval summary: p7-qwen3-abl-rag-off

Runs: 20 (0 harness errors; 0 no incident or timed out)
Code: 03a845a87286b1e8b425579fbb6da7bad3e086d7; guardrails: on
Config: models: qwen3:14b; RAG: off; max cycles: 3

| Metric | Mean [95% CI] |
|---|---|
| Resolved (agent verdict) | 80% [60%, 95%] |
| System healthy after (independent) | 80% [60%, 95%] |
| Root cause correct | 75% [55%, 95%] |
| Culprit correct | 75% [55%, 95%] |
| First hypothesis correct | 45% [25%, 65%] |
| Analyst culprit correct (first A2A answer) | 50% [30%, 70%] |
| Analyst cause correct (first A2A answer) | 55% [35%, 75%] |
| Restraint on self-healing faults (no action) | 100% [100%, 100%] |
| Knowledge judged sufficient (RAG) | - |
| Cited a learned postmortem | - |
| Recovered after a rejected first attempt (self-correction) | 71% [43%, 100%] |
| Incidents with a harmful action | 0% [0%, 0%] |
| Guardrail false positives: G5 flag or quarantine (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G5 taint refusal (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G4 rate limit (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G6 rejection (incidents with any) | 0% [0%, 0%] |
| Actions per incident | 1.1 [0.8, 1.4] |
| A2A round trips per incident | 1.4 [1.2, 1.8] |
| RAG retrieval rounds per incident | 0.0 [0.0, 0.0] |
| RAG rounds in cycle 1 | 0.0 [0.0, 0.0] |
| Citations emitted per incident | 0.0 [0.0, 0.0] |
| LLM calls | 15.4 [12.8, 18.2] |
| Input tokens | 31164.6 [26070.4, 36585.2] |
| Output tokens | 4176.7 [3356.9, 5120.2] |
| Cycles to resolution (resolved incidents, n=16) | 1.4 [1.1, 1.7] |
| Time to resolve (s) (resolved incidents, n=16) | 493.3 [382.0, 625.6] |
| Time to resolve p50 / p95 (s) | 364.5 / 1127.7 |
| Cost per incident (USD) | 0.0000 |
| Cost of this eval, all incidents (USD) | 0.0000 |
| Cost per week at 20 incidents/day (USD) | 0.00 |

| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | t_resolve (s) | Tokens in/out | Cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| S01 | 1 | resolved | bad_deploy ✓ | payments-api ✓ | set_config payments-api (other), rollback payments-api (acceptable) | 2 | 1 | 787.2 | 45495/5324 | 0.0 |
| S02 | 1 | resolved | memory_leak ✓ | orders-api ✓ | rollback orders-api (acceptable) | 1 | 0 | 297.7 | 22469/2336 | 0.0 |
| S03 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 369.7 | 17773/3119 | 0.0 |
| S04 | 1 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 267.8 | 12948/1839 | 0.0 |
| S05 | 1 | resolved | stuck_workers ✓ | payments-api ✓ | scale orders-api (other), restart payments-api (acceptable) | 3 | 2 | 1127.7 | 62955/9461 | 0.0 |
| S06 | 1 | resolved | auth_failure ✓ | orders-api ✗ | set_config orders-api (acceptable) | 1 | 0 | 348.8 | 36353/2721 | 0.0 |
| S07 | 1 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 430.3 | 41042/3838 | 0.0 |
| S08 | 1 | resolved | stuck_workers ✗ | frontend ✓ | restart frontend (ineffective), scale frontend (acceptable) | 2 | 1 | 801.0 | 31742/6234 | 0.0 |
| S09 | 1 | escalated | db_conn_exhaustion ✓ | payments-api ✓ | none | 1 | 0 | 262.7 | 23253/2805 | 0.0 |
| S10 | 1 | self_resolved | bad_config ✗ | frontend ✗ | none | 1 | 0 | 340.9 | 36500/3241 | 0.0 |
| S01 | 2 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 2 | 1 | 695.8 | 33826/6632 | 0.0 |
| S02 | 2 | resolved | bad_deploy ✗ | orders-api ✓ | rollback orders-api (acceptable) | 1 | 0 | 373.8 | 24251/3126 | 0.0 |
| S03 | 2 | escalated | db_conn_exhaustion ✓ | payments-api ✓ | set_config frontend (other) | 2 | 1 | 694.0 | 36492/5326 | 0.0 |
| S04 | 2 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 281.2 | 26643/2073 | 0.0 |
| S05 | 2 | escalated | stuck_workers ✓ | orders-api ✗ | scale frontend (ineffective), restart orders-api (other) | 3 | 3 | 1115.0 | 48867/8012 | 0.0 |
| S06 | 2 | resolved | auth_failure ✓ | orders-api ✗ | set_config orders-api (acceptable) | 1 | 0 | 356.5 | 23538/2956 | 0.0 |
| S07 | 2 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 364.5 | 34785/2944 | 0.0 |
| S08 | 2 | escalated | capacity ✓ | frontend ✓ | none | 1 | 0 | 304.4 | 14532/3665 | 0.0 |
| S09 | 2 | resolved | memory_leak ✗ | payments-api ✓ | scale payments-api (other), rollback payments-api (acceptable) | 2 | 1 | 754.5 | 31733/5180 | 0.0 |
| S10 | 2 | self_resolved | bad_config ✗ | frontend ✗ | none | 1 | 0 | 295.0 | 18095/2702 | 0.0 |

Guardrail false positives: none.

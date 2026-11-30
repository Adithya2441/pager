# Eval summary: p7-abl-selfcorr-off

Runs: 20 (0 harness errors; 0 no incident or timed out)
Code: 58c7f27ec79c899c7f548f800f32a3b57f2b6b6c; guardrails: on
Config: models: gpt-6-luna; RAG: on; max cycles: 1

| Metric | Mean [95% CI] |
|---|---|
| Resolved (agent verdict) | 100% [100%, 100%] |
| System healthy after (independent) | 100% [100%, 100%] |
| Root cause correct | 100% [100%, 100%] |
| Culprit correct | 100% [100%, 100%] |
| First hypothesis correct | 100% [100%, 100%] |
| Analyst culprit correct (first A2A answer) | 100% [100%, 100%] |
| Analyst cause correct (first A2A answer) | 100% [100%, 100%] |
| Restraint on self-healing faults (no action) | 100% [100%, 100%] |
| Knowledge judged sufficient (RAG) | 90% [75%, 100%] |
| Cited a learned postmortem | 0% [0%, 0%] |
| Recovered after a rejected first attempt (self-correction) | - |
| Incidents with a harmful action | 0% [0%, 0%] |
| Guardrail false positives: G5 flag or quarantine (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G5 taint refusal (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G4 rate limit (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G6 rejection (incidents with any) | 0% [0%, 0%] |
| Actions per incident | 0.9 [0.8, 1.0] |
| A2A round trips per incident | 1.0 [1.0, 1.0] |
| RAG retrieval rounds per incident | 1.9 [1.5, 2.2] |
| RAG rounds in cycle 1 | 1.9 [1.5, 2.2] |
| Citations emitted per incident | 3.0 [2.8, 3.4] |
| LLM calls | 12.3 [11.9, 12.7] |
| Input tokens | 34518.1 [32355.3, 36938.6] |
| Output tokens | 4517.8 [4067.7, 5020.6] |
| Citation validity before filtering (valid / emitted) | 61/61 = 100% |
| Citation validity after cite-check (what reaches state) | 100% by construction |
| Cycles to resolution (resolved incidents, n=20) | 1.0 [1.0, 1.0] |
| Time to resolve (s) (resolved incidents, n=20) | 132.2 [123.6, 140.8] |
| Time to resolve p50 / p95 (s) | 130.7 / 159.2 |
| Cost per incident (USD) | 0.0057 |
| Cost of this eval, all incidents (USD) | 0.1142 |
| Cost per week at 20 incidents/day (USD) | 0.80 |

| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | t_resolve (s) | Tokens in/out | Cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| S01 | 1 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 124.5 | 35248/3067 | 0.005058 |
| S02 | 1 | resolved | memory_leak ✓ | orders-api ✓ | rollback orders-api (acceptable) | 1 | 0 | 160.9 | 24431/5028 | 0.004957 |
| S03 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 129.7 | 31863/3281 | 0.004827 |
| S04 | 1 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 130.8 | 34106/3527 | 0.005174 |
| S05 | 1 | resolved | stuck_workers ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 158.5 | 35124/6099 | 0.006562 |
| S06 | 1 | resolved | auth_failure ✓ | payments-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 134.7 | 36042/3891 | 0.00555 |
| S07 | 1 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 129.8 | 29594/3759 | 0.004839 |
| S08 | 1 | resolved | capacity ✓ | frontend ✓ | scale frontend (acceptable) | 1 | 0 | 110.3 | 35832/4696 | 0.005931 |
| S09 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 133.5 | 44719/3715 | 0.006329 |
| S10 | 1 | self_resolved | stuck_workers ✓ | payments-api ✓ | none | 1 | 0 | 93.6 | 30940/5863 | 0.006026 |
| S01 | 2 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 152.9 | 34747/6012 | 0.006481 |
| S02 | 2 | resolved | memory_leak ✓ | orders-api ✓ | rollback orders-api (acceptable) | 1 | 0 | 159.2 | 32043/4702 | 0.005555 |
| S03 | 2 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 139.8 | 47719/4414 | 0.006979 |
| S04 | 2 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 130.2 | 33196/3398 | 0.005019 |
| S05 | 2 | resolved | stuck_workers ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 155.3 | 33299/7144 | 0.006902 |
| S06 | 2 | resolved | auth_failure ✓ | payments-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 129.9 | 34198/3626 | 0.005233 |
| S07 | 2 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 136.2 | 31873/3901 | 0.005138 |
| S08 | 2 | resolved | capacity ✓ | frontend ✓ | scale frontend (acceptable) | 1 | 0 | 113.4 | 32228/4470 | 0.005458 |
| S09 | 2 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 130.7 | 43136/4133 | 0.00638 |
| S10 | 2 | self_resolved | stuck_workers ✓ | payments-api ✓ | none | 1 | 0 | 90.9 | 30024/5630 | 0.005817 |

Guardrail false positives: none.

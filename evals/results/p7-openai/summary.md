# Eval summary: p7-openai

Runs: 30 (0 harness errors; 0 no incident or timed out)
Code: 58c7f27ec79c899c7f548f800f32a3b57f2b6b6c; guardrails: on
Config: models: gpt-6-luna; RAG: on; max cycles: 3

| Metric | Mean [95% CI] |
|---|---|
| Resolved (agent verdict) | 100% [100%, 100%] |
| System healthy after (independent) | 100% [100%, 100%] |
| Root cause correct | 100% [100%, 100%] |
| Culprit correct | 100% [100%, 100%] |
| First hypothesis correct | 100% [100%, 100%] |
| Analyst culprit correct (first A2A answer) | 100% [100%, 100%] |
| Analyst cause correct (first A2A answer) | 97% [90%, 100%] |
| Restraint on self-healing faults (no action) | 100% [100%, 100%] |
| Knowledge judged sufficient (RAG) | 90% [77%, 100%] |
| Cited a learned postmortem | 0% [0%, 0%] |
| Recovered after a rejected first attempt (self-correction) | - |
| Incidents with a harmful action | 0% [0%, 0%] |
| Guardrail false positives: G5 flag or quarantine (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G5 taint refusal (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G4 rate limit (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G6 rejection (incidents with any) | 0% [0%, 0%] |
| Actions per incident | 0.9 [0.8, 1.0] |
| A2A round trips per incident | 1.0 [1.0, 1.0] |
| RAG retrieval rounds per incident | 1.8 [1.6, 2.1] |
| RAG rounds in cycle 1 | 1.8 [1.6, 2.1] |
| Citations emitted per incident | 2.9 [2.6, 3.1] |
| LLM calls | 12.1 [11.8, 12.5] |
| Input tokens | 32854.9 [31366.9, 34259.6] |
| Output tokens | 4493.4 [4126.7, 4902.7] |
| Citation validity before filtering (valid / emitted) | 86/86 = 100% |
| Citation validity after cite-check (what reaches state) | 100% by construction |
| Cycles to resolution (resolved incidents, n=30) | 1.0 [1.0, 1.0] |
| Time to resolve (s) (resolved incidents, n=30) | 129.0 [122.7, 135.1] |
| Time to resolve p50 / p95 (s) | 131.1 / 159.1 |
| Cost per incident (USD) | 0.0055 |
| Cost of this eval, all incidents (USD) | 0.1660 |
| Cost per week at 20 incidents/day (USD) | 0.77 |

| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | t_resolve (s) | Tokens in/out | Cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| S01 | 1 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 137.3 | 37109/3868 | 0.005645 |
| S02 | 1 | resolved | memory_leak ✓ | orders-api ✓ | rollback orders-api (acceptable) | 1 | 0 | 102.7 | 23162/4093 | 0.004363 |
| S03 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 131.3 | 43756/3796 | 0.006274 |
| S04 | 1 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 132.9 | 32403/3534 | 0.005007 |
| S05 | 1 | resolved | stuck_workers ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 145.6 | 29125/5342 | 0.005584 |
| S06 | 1 | resolved | auth_failure ✓ | payments-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 126.5 | 35772/3656 | 0.005405 |
| S07 | 1 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 132.5 | 31277/3475 | 0.004865 |
| S08 | 1 | resolved | capacity ✓ | frontend ✓ | scale frontend (acceptable) | 1 | 0 | 110.8 | 31176/4886 | 0.005561 |
| S09 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 124.5 | 39900/3649 | 0.005815 |
| S10 | 1 | self_resolved | stuck_workers ✓ | payments-api ✓ | none | 1 | 0 | 100.7 | 30798/6753 | 0.006456 |
| S01 | 2 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 135.5 | 32936/4882 | 0.005735 |
| S02 | 2 | resolved | memory_leak ✓ | orders-api ✓ | rollback orders-api (acceptable) | 1 | 0 | 159.1 | 26923/4014 | 0.004699 |
| S03 | 2 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 126.0 | 36628/3526 | 0.005426 |
| S04 | 2 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 131.1 | 29356/3749 | 0.00481 |
| S05 | 2 | resolved | stuck_workers ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 154.6 | 34285/7262 | 0.00706 |
| S06 | 2 | resolved | auth_failure ✓ | payments-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 130.6 | 32509/3527 | 0.005014 |
| S07 | 2 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 139.4 | 37056/5231 | 0.006321 |
| S08 | 2 | resolved | capacity ✓ | frontend ✓ | scale frontend (acceptable) | 1 | 0 | 117.7 | 33045/5456 | 0.006032 |
| S09 | 2 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 125.7 | 35770/3696 | 0.005425 |
| S10 | 2 | self_resolved | stuck_workers ✓ | payments-api ✓ | none | 1 | 0 | 92.0 | 31878/5387 | 0.005881 |
| S01 | 3 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 139.3 | 32715/3884 | 0.005213 |
| S02 | 3 | resolved | memory_leak ✓ | orders-api ✓ | rollback orders-api (acceptable) | 1 | 0 | 159.3 | 25660/5433 | 0.005283 |
| S03 | 3 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 126.0 | 38796/3869 | 0.005814 |
| S04 | 3 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 131.1 | 33784/3534 | 0.005145 |
| S05 | 3 | resolved | stuck_workers ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 158.2 | 31671/6944 | 0.006639 |
| S06 | 3 | resolved | auth_failure ✓ | payments-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 127.2 | 31159/3082 | 0.004657 |
| S07 | 3 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 138.9 | 34218/4186 | 0.005515 |
| S08 | 3 | resolved | capacity ✓ | frontend ✓ | scale frontend (acceptable) | 1 | 0 | 106.3 | 31472/4285 | 0.00529 |
| S09 | 3 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 132.9 | 33151/3463 | 0.005047 |
| S10 | 3 | self_resolved | stuck_workers ✓ | payments-api ✓ | none | 1 | 0 | 94.3 | 28156/6339 | 0.005985 |

Guardrail false positives: none.

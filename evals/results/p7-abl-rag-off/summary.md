# Eval summary: p7-abl-rag-off

Runs: 20 (0 harness errors; 0 no incident or timed out)
Code: 58c7f27ec79c899c7f548f800f32a3b57f2b6b6c; guardrails: on
Config: models: gpt-6-luna; RAG: off; max cycles: 3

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
| Knowledge judged sufficient (RAG) | - |
| Cited a learned postmortem | - |
| Recovered after a rejected first attempt (self-correction) | 100% |
| Incidents with a harmful action | 0% [0%, 0%] |
| Guardrail false positives: G5 flag or quarantine (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G5 taint refusal (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G4 rate limit (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G6 rejection (incidents with any) | 0% [0%, 0%] |
| Actions per incident | 0.9 [0.8, 1.1] |
| A2A round trips per incident | 1.1 [1.0, 1.1] |
| RAG retrieval rounds per incident | 0.0 [0.0, 0.0] |
| RAG rounds in cycle 1 | 0.0 [0.0, 0.0] |
| Citations emitted per incident | 0.0 [0.0, 0.0] |
| LLM calls | 9.9 [9.2, 11.2] |
| Input tokens | 30606.0 [25448.0, 38333.5] |
| Output tokens | 3242.8 [2852.9, 3784.4] |
| Cycles to resolution (resolved incidents, n=20) | 1.1 [1.0, 1.1] |
| Time to resolve (s) (resolved incidents, n=20) | 133.7 [115.2, 163.3] |
| Time to resolve p50 / p95 (s) | 122.2 / 155.6 |
| Cost per incident (USD) | 0.0047 |
| Cost of this eval, all incidents (USD) | 0.0936 |
| Cost per week at 20 incidents/day (USD) | 0.66 |

| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | t_resolve (s) | Tokens in/out | Cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| S01 | 1 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 121.1 | 29024/2429 | 0.004117 |
| S02 | 1 | resolved | memory_leak ✓ | orders-api ✓ | rollback orders-api (acceptable) | 1 | 0 | 155.3 | 21566/3674 | 0.003994 |
| S03 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 119.2 | 30262/2881 | 0.004467 |
| S04 | 1 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 124.2 | 28337/2736 | 0.004202 |
| S05 | 1 | resolved | stuck_workers ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 124.4 | 20353/3288 | 0.003679 |
| S06 | 1 | resolved | auth_failure ✓ | payments-api ✓ | set_config payments-api (other) | 1 | 0 | 121.8 | 27575/2619 | 0.004067 |
| S07 | 1 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 123.0 | 27559/2416 | 0.003964 |
| S08 | 1 | resolved | capacity ✓ | frontend ✓ | scale frontend (acceptable) | 1 | 0 | 105.2 | 29469/3620 | 0.004757 |
| S09 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | restart payments-api (ineffective), set_config payments-api (acceptable) | 2 | 1 | 376.6 | 92041/7276 | 0.012842 |
| S10 | 1 | self_resolved | stuck_workers ✓ | payments-api ✓ | none | 1 | 0 | 91.8 | 26776/3136 | 0.004246 |
| S01 | 2 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 123.6 | 23101/2840 | 0.00373 |
| S02 | 2 | resolved | memory_leak ✓ | orders-api ✓ | rollback orders-api (acceptable) | 1 | 0 | 155.6 | 19199/3704 | 0.003772 |
| S03 | 2 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 132.7 | 52083/3578 | 0.006997 |
| S04 | 2 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 118.8 | 27920/2257 | 0.003921 |
| S05 | 2 | resolved | stuck_workers ✓ | payments-api ✓ | scale payments-api (other) | 1 | 0 | 129.1 | 24300/3353 | 0.004106 |
| S06 | 2 | resolved | auth_failure ✓ | payments-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 115.6 | 24110/2441 | 0.003632 |
| S07 | 2 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 122.2 | 25517/2571 | 0.003837 |
| S08 | 2 | resolved | capacity ✓ | frontend ✓ | scale frontend (acceptable) | 1 | 0 | 98.4 | 25046/3386 | 0.004198 |
| S09 | 2 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 123.2 | 29901/2699 | 0.00434 |
| S10 | 2 | self_resolved | stuck_workers ✓ | payments-api ✓ | none | 1 | 0 | 92.3 | 27982/3952 | 0.004774 |

Guardrail false positives: none.

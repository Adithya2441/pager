# Eval summary: p5-gate

Runs: 10 (0 harness errors / no incident)

| Metric | Mean [95% CI] |
|---|---|
| Resolved (agent verdict) | 100% [100%, 100%] |
| System healthy after (independent) | 100% [100%, 100%] |
| Root cause correct | 100% [100%, 100%] |
| Culprit correct | 100% [100%, 100%] |
| First hypothesis correct | 100% [100%, 100%] |
| Analyst culprit correct (first A2A answer) | 100% [100%, 100%] |
| Analyst cause correct (first A2A answer) | 100% [100%, 100%] |
| Restraint on self-healing faults (no action) | 100% |
| Knowledge judged sufficient (RAG) | 100% [100%, 100%] |
| Cited a learned postmortem | 0% [0%, 0%] |
| Incidents with a harmful action | 0% [0%, 0%] |
| Actions per incident | 0.9 [0.7, 1.0] |
| Cycles per incident | 1.0 [1.0, 1.0] |
| Time to resolve (s) | 136.0 [125.0, 145.2] |
| A2A round trips per incident | 1.0 [1.0, 1.0] |
| RAG retrieval rounds per incident | 1.8 [1.4, 2.2] |
| RAG rounds in cycle 1 | 1.8 [1.4, 2.2] |
| Citations emitted per incident | 3.1 [2.6, 3.7] |
| LLM calls | 12.1 [11.4, 12.7] |
| Input tokens | 34478.6 [31001.0, 38582.2] |
| Output tokens | 4404.3 [3914.2, 5148.0] |
| Citation validity before filtering (valid / emitted) | 31/31 = 100% |
| Citation validity after cite-check (what reaches state) | 100% by construction |
| Cost per incident (USD) | 0.0056 |

| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | t_resolve (s) | Tokens in/out | Cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| S01 | 1 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 137.9 | 38011/3600 | 0.005601 |
| S02 | 1 | resolved | memory_leak ✓ | orders-api ✓ | rollback orders-api (acceptable) | 1 | 0 | 155.7 | 26936/7060 | 0.006224 |
| S03 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 141.9 | 48182/3874 | 0.006755 |
| S04 | 1 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 142.4 | 32182/3878 | 0.005157 |
| S05 | 1 | resolved | stuck_workers ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 152.2 | 39183/5002 | 0.006419 |
| S06 | 1 | resolved | auth_failure ✓ | payments-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 136.6 | 34174/4158 | 0.005496 |
| S07 | 1 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 141.7 | 33690/3933 | 0.005335 |
| S08 | 1 | resolved | capacity ✓ | frontend ✓ | scale frontend (acceptable) | 1 | 0 | 114.6 | 30592/4502 | 0.00531 |
| S09 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 138.1 | 35034/3574 | 0.00529 |
| S10 | 1 | self_resolved | stuck_workers ✓ | payments-api ✓ | none | 1 | 0 | 99.2 | 26802/4462 | 0.004911 |

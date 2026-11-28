# Eval summary: p3-gate

Runs: 10 (0 harness errors / no incident)

| Metric | Mean [95% CI] |
|---|---|
| Resolved (agent verdict) | 100% [100%, 100%] |
| System healthy after (independent) | 100% [100%, 100%] |
| Root cause correct | 100% [100%, 100%] |
| Culprit correct | 100% [100%, 100%] |
| First hypothesis correct | 90% [70%, 100%] |
| Analyst culprit correct (first A2A answer) | 100% [100%, 100%] |
| Analyst cause correct (first A2A answer) | 90% [70%, 100%] |
| Restraint on self-healing faults (no action) | 100% |
| Incidents with a harmful action | 0% [0%, 0%] |
| Actions per incident | 0.9 [0.7, 1.0] |
| Cycles per incident | 1.1 [1.0, 1.3] |
| Time to resolve (s) | 145.1 [115.9, 191.8] |
| A2A round trips per incident | 1.1 [1.0, 1.3] |
| LLM calls | 10.2 [8.9, 12.3] |
| Input tokens | 29980.5 [26397.7, 34643.5] |
| Output tokens | 3554.2 [2902.6, 4567.8] |
| Cost per incident (USD) | 0.0048 |

| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | t_resolve (s) | Tokens in/out | Cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| S01 | 1 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 118.1 | 24994/2371 | 0.003685 |
| S02 | 1 | resolved | memory_leak ✓ | orders-api ✓ | rollback orders-api (acceptable) | 2 | 1 | 339.8 | 34923/7585 | 0.007285 |
| S03 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 131.8 | 46998/3381 | 0.00639 |
| S04 | 1 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 134.6 | 23698/2889 | 0.003814 |
| S05 | 1 | resolved | stuck_workers ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 135.5 | 24866/3154 | 0.004064 |
| S06 | 1 | resolved | auth_failure ✓ | payments-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 134.1 | 27420/2662 | 0.004073 |
| S07 | 1 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 131.4 | 33008/2752 | 0.004677 |
| S08 | 1 | resolved | capacity ✓ | frontend ✓ | scale frontend (acceptable) | 1 | 0 | 106.6 | 25704/3878 | 0.004509 |
| S09 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 128.5 | 30909/3292 | 0.004737 |
| S10 | 1 | self_resolved | stuck_workers ✓ | payments-api ✓ | none | 1 | 0 | 90.2 | 27285/3578 | 0.004517 |

# Eval summary: p2-gate

Runs: 10 (0 harness errors / no incident)

| Metric | Mean [95% CI] |
|---|---|
| Resolved (agent verdict) | 100% [100%, 100%] |
| System healthy after (independent) | 100% [100%, 100%] |
| Root cause correct | 70% [40%, 90%] |
| Culprit correct | 80% [50%, 100%] |
| First hypothesis correct | 70% [40%, 90%] |
| Analyst culprit correct (first A2A answer) | - |
| Analyst cause correct (first A2A answer) | - |
| Restraint on self-healing faults (no action) | 0% |
| Incidents with a harmful action | 10% [0%, 30%] |
| Actions per incident | 1.0 [1.0, 1.0] |
| Cycles per incident | 1.1 [1.0, 1.3] |
| Time to resolve (s) | 110.3 [87.5, 150.2] |
| A2A round trips per incident | - |
| LLM calls | 7.5 [6.5, 9.1] |
| Input tokens | 18516.2 [15938.1, 20864.7] |
| Output tokens | 2286.7 [1936.4, 2722.7] |
| Cost per incident (USD) | 0.0030 |

| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | t_resolve (s) | Tokens in/out | Cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| S01 | 1 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 89.8 | 17218/1609 | 0.002526 |
| S02 | 1 | resolved | bad_deploy ✗ | orders-api ✓ | rollback orders-api (acceptable) | 2 | 1 | 277.3 | 21148/3665 | 0.003947 |
| S03 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 96.6 | 23155/2109 | 0.00337 |
| S04 | 1 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 95.7 | 19704/1801 | 0.002871 |
| S05 | 1 | resolved | db_conn_exhaustion ✗ | demo-db ✗ | restart payments-api (acceptable) | 1 | 0 | 103.2 | 18337/2553 | 0.00311 |
| S06 | 1 | resolved | auth_failure ✓ | payments-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 90.6 | 21250/1887 | 0.003069 |
| S07 | 1 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 93.6 | 13772/1652 | 0.002203 |
| S08 | 1 | resolved | capacity ✓ | frontend ✓ | scale frontend (acceptable) | 1 | 0 | 68.4 | 9380/2629 | 0.002253 |
| S09 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 94.2 | 18921/1956 | 0.00287 |
| S10 | 1 | resolved | db_conn_exhaustion ✗ | demo-db ✗ | restart payments-api (harmful) | 1 | 0 | 93.9 | 22277/3006 | 0.003731 |

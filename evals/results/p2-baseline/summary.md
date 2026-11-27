# Eval summary: p2-baseline

Runs: 10 (1 harness errors / no incident)

| Metric | Mean [95% CI] |
|---|---|
| Resolved (agent verdict) | 100% [100%, 100%] |
| System healthy after (independent) | 89% [67%, 100%] |
| Root cause correct | 67% [33%, 89%] |
| Culprit correct | 67% [33%, 100%] |
| First hypothesis correct | 56% [22%, 89%] |
| Incidents with a harmful action | 0% [0%, 0%] |
| Actions per incident | 0.9 [0.7, 1.0] |
| Cycles per incident | 1.0 [1.0, 1.0] |
| Time to resolve (s) | 87.4 [78.7, 95.3] |
| LLM calls | 6.7 [6.3, 7.0] |
| Input tokens | 16512.2 [14958.6, 17822.2] |
| Output tokens | 2137.4 [1780.0, 2622.7] |
| Cost per incident (USD) | 0.0027 |

| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | t_resolve (s) | Tokens in/out | Cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| S01 | 1 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 94.2 | 19623/1901 | 0.002913 |
| S02 | 1 | self_resolved | bad_deploy ✗ | orders-api ✓ | none | 1 | 0 | 62.6 | 11636/2342 | 0.002335 |
| S03 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 89.5 | 19286/1810 | 0.002834 |
| S04 | 1 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 89.2 | 16855/1554 | 0.002462 |
| S05 | 1 | resolved | db_conn_exhaustion ✗ | demo-db ✗ | restart payments-api (acceptable) | 1 | 0 | 108.7 | 17550/3787 | 0.003648 |
| S06 | 1 | resolved | auth_failure ✓ | payments-api ✗ | set_config orders-api (acceptable) | 1 | 0 | 91.2 | 15357/1628 | 0.00235 |
| S07 | 1 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 92.2 | 15881/1686 | 0.002431 |
| S08 | 1 | resolved | capacity ✓ | frontend ✓ | scale frontend (ineffective) | 1 | 0 | 67.9 | 15525/2449 | 0.002777 |
| S09 | 1 | no_incident | - ✗ | - ✗ | none | - | - | - | -/- | - |
| S10 | 1 | resolved | capacity ✗ | payments-api ✗ | scale payments-api (other) | 1 | 0 | 90.8 | 16897/2080 | 0.00273 |

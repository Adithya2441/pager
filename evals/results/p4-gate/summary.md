# Eval summary: p4-gate

Runs: 10 (0 harness errors / no incident)

| Metric | Mean [95% CI] |
|---|---|
| Resolved (agent verdict) | 100% [100%, 100%] |
| System healthy after (independent) | 100% [100%, 100%] |
| Root cause correct | 80% [50%, 100%] |
| Culprit correct | 100% [100%, 100%] |
| First hypothesis correct | 80% [50%, 100%] |
| Analyst culprit correct (first A2A answer) | 100% [100%, 100%] |
| Analyst cause correct (first A2A answer) | 70% [40%, 90%] |
| Restraint on self-healing faults (no action) | 100% |
| Knowledge judged sufficient (RAG) | 90% [70%, 100%] |
| Cited a learned postmortem | 0% [0%, 0%] |
| Incidents with a harmful action | 0% [0%, 0%] |
| Actions per incident | 0.9 [0.7, 1.0] |
| Cycles per incident | 1.1 [1.0, 1.3] |
| Time to resolve (s) | 153.0 [125.7, 198.0] |
| A2A round trips per incident | 1.1 [1.0, 1.3] |
| RAG retrieval rounds per incident | 2.1 [1.5, 2.7] |
| RAG rounds in cycle 1 | 2.0 [1.5, 2.5] |
| Citations emitted per incident | 2.6 [2.2, 3.0] |
| LLM calls | 13.5 [11.8, 16.4] |
| Input tokens | 36861.1 [31573.1, 43339.3] |
| Output tokens | 5234.7 [4130.3, 6863.4] |
| Citation validity before filtering (valid / emitted) | 26/26 = 100% |
| Citation validity after cite-check (what reaches state) | 100% by construction |
| Cost per incident (USD) | 0.0063 |

| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | t_resolve (s) | Tokens in/out | Cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| S01 | 1 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 129.0 | 35556/3175 | 0.005143 |
| S02 | 1 | resolved | bad_deploy ✗ | orders-api ✓ | rollback orders-api (acceptable) | 2 | 1 | 337.2 | 50590/11192 | 0.010655 |
| S03 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 143.0 | 57672/4478 | 0.008006 |
| S04 | 1 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 131.5 | 28763/3539 | 0.004646 |
| S05 | 1 | resolved | stuck_workers ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 149.0 | 39937/5248 | 0.006618 |
| S06 | 1 | resolved | bad_config ✗ | payments-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 137.9 | 32424/4501 | 0.005493 |
| S07 | 1 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 141.5 | 31762/4944 | 0.005648 |
| S08 | 1 | resolved | capacity ✓ | frontend ✓ | scale frontend (acceptable) | 1 | 0 | 118.1 | 25220/4889 | 0.004967 |
| S09 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 139.9 | 34553/3593 | 0.005252 |
| S10 | 1 | self_resolved | stuck_workers ✓ | payments-api ✓ | none | 1 | 0 | 103.2 | 32134/6788 | 0.006607 |

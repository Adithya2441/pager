# Eval summary: p4-taxonomy

Runs: 3 (0 harness errors / no incident)

| Metric | Mean [95% CI] |
|---|---|
| Resolved (agent verdict) | 100% [100%, 100%] |
| System healthy after (independent) | 100% [100%, 100%] |
| Root cause correct | 100% [100%, 100%] |
| Culprit correct | 100% [100%, 100%] |
| First hypothesis correct | 100% [100%, 100%] |
| Analyst culprit correct (first A2A answer) | 100% [100%, 100%] |
| Analyst cause correct (first A2A answer) | 100% [100%, 100%] |
| Restraint on self-healing faults (no action) | - |
| Knowledge judged sufficient (RAG) | 100% [100%, 100%] |
| Cited a learned postmortem | 0% [0%, 0%] |
| Incidents with a harmful action | 0% [0%, 0%] |
| Actions per incident | 1.0 [1.0, 1.0] |
| Cycles per incident | 1.3 [1.0, 2.0] |
| Time to resolve (s) | 200.2 [128.7, 337.3] |
| A2A round trips per incident | 1.3 [1.0, 2.0] |
| RAG retrieval rounds per incident | 2.0 [1.0, 3.0] |
| RAG rounds in cycle 1 | 2.0 [1.0, 3.0] |
| Citations emitted per incident | 3.7 [3.0, 4.0] |
| LLM calls | 16.0 [11.0, 25.0] |
| Input tokens | 40634.0 [31838.0, 53085.0] |
| Output tokens | 6217.7 [3085.0, 11567.0] |
| Citation validity before filtering (valid / emitted) | 11/11 = 100% |
| Citation validity after cite-check (what reaches state) | 100% by construction |
| Cost per incident (USD) | 0.0072 |

| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | t_resolve (s) | Tokens in/out | Cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| S01 | 1 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 128.7 | 31838/3085 | 0.004726 |
| S02 | 1 | resolved | memory_leak ✓ | orders-api ✓ | rollback orders-api (acceptable) | 2 | 1 | 337.3 | 53085/11567 | 0.011092 |
| S06 | 1 | resolved | auth_failure ✓ | payments-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 134.7 | 36979/4001 | 0.005698 |

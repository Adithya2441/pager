# Eval summary: p4-memory

Runs: 2 (0 harness errors / no incident)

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
| Cited a learned postmortem | 50% [0%, 100%] |
| Incidents with a harmful action | 0% [0%, 0%] |
| Actions per incident | 1.0 [1.0, 1.0] |
| Cycles per incident | 1.0 [1.0, 1.0] |
| Time to resolve (s) | 130.1 [126.9, 133.3] |
| A2A round trips per incident | 1.0 [1.0, 1.0] |
| RAG retrieval rounds per incident | 1.5 [1.0, 2.0] |
| RAG rounds in cycle 1 | 1.5 [1.0, 2.0] |
| Citations emitted per incident | 4.0 [3.0, 5.0] |
| LLM calls | 11.5 [11.0, 12.0] |
| Input tokens | 32706.0 [31346.0, 34066.0] |
| Output tokens | 3248.0 [3043.0, 3453.0] |
| Citation validity before filtering (valid / emitted) | 8/8 = 100% |
| Citation validity after cite-check (what reaches state) | 100% by construction |
| Cost per incident (USD) | 0.0049 |

| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | t_resolve (s) | Tokens in/out | Cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| S01 | 1 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 133.3 | 34066/3453 | 0.005133 |
| S01 | 2 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 126.9 | 31346/3043 | 0.004656 |

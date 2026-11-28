# Eval summary: p4-gate-prereview

Runs: 1 (0 harness errors / no incident)

| Metric | Mean [95% CI] |
|---|---|
| Resolved (agent verdict) | 100% |
| System healthy after (independent) | 100% |
| Root cause correct | 100% |
| Culprit correct | 100% |
| First hypothesis correct | 100% |
| Analyst culprit correct (first A2A answer) | 100% |
| Analyst cause correct (first A2A answer) | 100% |
| Restraint on self-healing faults (no action) | - |
| Knowledge judged sufficient (RAG) | 100% |
| Cited a learned postmortem | 0% |
| Incidents with a harmful action | 0% |
| Actions per incident | 1.0 |
| Cycles per incident | 1.0 |
| Time to resolve (s) | 129.9 |
| A2A round trips per incident | 1.0 |
| RAG retrieval rounds per incident | 2.0 |
| RAG rounds in cycle 1 | 2.0 |
| Citations emitted per incident | 4.0 |
| LLM calls | 12.0 |
| Input tokens | 39200.0 |
| Output tokens | 3976.0 |
| Citation validity before filtering (valid / emitted) | 4/4 = 100% |
| Citation validity after cite-check (what reaches state) | 100% by construction |
| Cost per incident (USD) | 0.0059 |

| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | t_resolve (s) | Tokens in/out | Cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| S01 | 1 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 129.9 | 39200/3976 | 0.005908 |

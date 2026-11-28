# Eval summary: p4-smoke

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
| Time to resolve (s) | 129.7 |
| A2A round trips per incident | 1.0 |
| RAG retrieval rounds per incident | 2.0 |
| RAG rounds in cycle 1 | 2.0 |
| Citations emitted per incident | 3.0 |
| LLM calls | 11.0 |
| Input tokens | 25002.0 |
| Output tokens | 3463.0 |
| Citation validity before filtering (valid / emitted) | 3/3 = 100% |
| Citation validity after cite-check (what reaches state) | 100% by construction |
| Cost per incident (USD) | 0.0042 |

| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | t_resolve (s) | Tokens in/out | Cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| S04 | 1 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 129.7 | 25002/3463 | 0.004232 |

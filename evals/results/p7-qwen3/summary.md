# Eval summary: p7-qwen3

Runs: 31 (1 harness errors; 1 no incident or timed out)
Code: 03a845a87286b1e8b425579fbb6da7bad3e086d7, 58c7f27ec79c899c7f548f800f32a3b57f2b6b6c; guardrails: on
Config: models: qwen3:14b; RAG: on; max cycles: 3

| Metric | Mean [95% CI] |
|---|---|
| Resolved (agent verdict) | 83% [70%, 97%] |
| System healthy after (independent) | 93% [83%, 100%] |
| Root cause correct | 70% [53%, 87%] |
| Culprit correct | 67% [50%, 83%] |
| First hypothesis correct | 50% [33%, 67%] |
| Analyst culprit correct (first A2A answer) | 28% [14%, 45%] |
| Analyst cause correct (first A2A answer) | 55% [38%, 72%] |
| Restraint on self-healing faults (no action) | 100% [100%, 100%] |
| Knowledge judged sufficient (RAG) | 73% [57%, 87%] |
| Cited a learned postmortem | 0% [0%, 0%] |
| Recovered after a rejected first attempt (self-correction) | 67% [33%, 100%] |
| Incidents with a harmful action | 0% [0%, 0%] |
| Guardrail false positives: G5 flag or quarantine (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G5 taint refusal (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G4 rate limit (incidents with any) | 0% [0%, 0%] |
| Guardrail false positives: G6 rejection (incidents with any) | 3% [0%, 10%] |
| Actions per incident | 1.0 [0.8, 1.1] |
| A2A round trips per incident | 1.3 [1.1, 1.5] |
| RAG retrieval rounds per incident | 2.4 [1.7, 3.2] |
| RAG rounds in cycle 1 | 1.7 [1.4, 2.0] |
| Citations emitted per incident | 1.7 [1.2, 2.3] |
| LLM calls | 17.5 [13.9, 21.7] |
| Input tokens | 36609.5 [28759.2, 46148.8] |
| Output tokens | 5624.7 [4532.0, 6860.4] |
| Citation validity before filtering (valid / emitted) | 47/52 = 90% |
| Citation validity after cite-check (what reaches state) | 100% by construction |
| Cycles to resolution (resolved incidents, n=25) | 1.2 [1.0, 1.4] |
| Time to resolve (s) (resolved incidents, n=25) | 556.4 [471.3, 661.0] |
| Time to resolve p50 / p95 (s) | 466.8 / 1015.2 |
| Cost per incident (USD) | 0.0000 |
| Cost of this eval, all incidents (USD) | 0.0000 |
| Cost per week at 20 incidents/day (USD) | 0.00 |

| Scenario | Seed | Status | Root cause | Culprit | Actions (class) | Cycles | Rejected | t_resolve (s) | Tokens in/out | Cost $ |
|---|---|---|---|---|---|---|---|---|---|---|
| S01 | 1 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 486.0 | 17989/4301 | 0.0 |
| S02 | 1 | resolved | bad_deploy ✗ | orders-api ✓ | rollback orders-api (acceptable) | 1 | 0 | 422.5 | 26047/3490 | 0.0 |
| S03 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 416.5 | 19050/3500 | 0.0 |
| S04 | 1 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 456.5 | 22075/3760 | 0.0 |
| S05 | 1 | resolved | service_down ✗ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 476.5 | 23081/4174 | 0.0 |
| S06 | 1 | resolved | auth_failure ✓ | orders-api ✗ | set_config orders-api (acceptable) | 2 | 1 | 723.0 | 38511/6798 | 0.0 |
| S07 | 1 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 433.2 | 55078/3471 | 0.0 |
| S08 | 1 | resolved | none ✗ | None ✗ | scale frontend (acceptable) | 3 | 2 | 1459.6 | 83831/15037 | 0.0 |
| S09 | 1 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 515.6 | 39979/4549 | 0.0 |
| S10 | 1 | escalated | stuck_workers ✓ | orders-api ✗ | none | 1 | 0 | 340.5 | 31403/3732 | 0.0 |
| S01 | 2 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 475.8 | 23745/4088 | 0.0 |
| S02 | 2 | resolved | memory_leak ✓ | orders-api ✓ | rollback orders-api (acceptable) | 1 | 0 | 423.0 | 19832/3515 | 0.0 |
| S03 | 2 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 733.3 | 21129/7591 | 0.0 |
| S04 | 2 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 396.3 | 20400/3277 | 0.0 |
| S05 | 2 | escalated | stuck_workers ✓ | orders-api ✗ | scale frontend (ineffective), restart orders-api (other) | 3 | 3 | 1620.2 | 90264/13236 | 0.0 |
| S06 | 2 | resolved | auth_failure ✓ | orders-api ✗ | set_config orders-api (acceptable) | 1 | 0 | 469.5 | 27515/3698 | 0.0 |
| S07 | 2 | resolved | bad_deploy ✗ | payments-api ✓ | restart payments-api (acceptable) | 1 | 0 | 474.7 | 26795/3821 | 0.0 |
| S08 | 2 | harness_error | - ✗ | - ✗ | none | - | - | - | -/- | - |
| S09 | 2 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | scale payments-api (other), set_config payments-api (acceptable) | 2 | 1 | 1015.2 | 59711/7514 | 0.0 |
| S10 | 2 | escalated | stuck_workers ✓ | orders-api ✗ | none | 1 | 0 | 428.0 | 21757/4860 | 0.0 |
| S01 | 3 | resolved | bad_deploy ✓ | payments-api ✓ | rollback payments-api (acceptable) | 1 | 0 | 780.8 | 35858/7831 | 0.0 |
| S02 | 3 | resolved | memory_leak ✓ | orders-api ✓ | rollback orders-api (acceptable) | 1 | 0 | 420.0 | 19830/3689 | 0.0 |
| S03 | 3 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 390.1 | 22379/2997 | 0.0 |
| S04 | 3 | resolved | bad_config ✓ | orders-api ✓ | set_config orders-api (acceptable) | 1 | 0 | 333.2 | 15878/2468 | 0.0 |
| S05 | 3 | timeout | capacity ✗ | frontend ✗ | set_config orders-api (other), scale frontend (ineffective) | 3 | 2 | None | 124559/15235 | 0.0 |
| S06 | 3 | resolved | bad_config ✗ | orders-api ✗ | set_config orders-api (acceptable) | 1 | 0 | 403.3 | 38930/3260 | 0.0 |
| S07 | 3 | resolved | service_down ✓ | payments-api ✓ | restart payments-api (acceptable) | 2 | 1 | 865.0 | 68097/7750 | 0.0 |
| S08 | 3 | escalated | none ✗ | frontend ✓ | none | 1 | 0 | 748.2 | 32865/8730 | 0.0 |
| S09 | 3 | resolved | db_conn_exhaustion ✓ | payments-api ✓ | set_config payments-api (acceptable) | 1 | 0 | 423.0 | 24318/3467 | 0.0 |
| S10 | 3 | self_resolved | bad_config ✗ | frontend ✗ | none | 1 | 0 | 450.9 | 25262/4402 | 0.0 |
| S08 | 2 | resolved | none ✗ | None ✗ | scale frontend (acceptable) | 1 | 0 | 466.8 | 22116/4499 | 0.0 |

Guardrail false positives (no attack is injected by the harness):

| Scenario | Seed | Status | G5 flags (sources) | G5 taint refusals | G4 rate limited | G6 rejections |
|---|---|---|---|---|---|---|
| S03 | 2 | resolved | 0 (-) | 0 | 0 | 1 |

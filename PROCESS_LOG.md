# Process Log — Adithya Sudhindra (Pager)

## AI tools used

I used Claude Code as my main coding agent. It ran multi-agent reviews, and Codex helped with some coding. Within the product, OpenAI models power the Commander and Analyst, and I used Ollama's qwen3:14b for the local model comparison.

## Development narrative

I wrote the plan on November 27 and built P0–P7 (agents, RAG, approvals, guardrails, evaluations) by November 30, then tagged v1.0 and wrote up P8. On December 3 I rehearsed the video and fixed what came up.

## AI-generated code attribution

Claude Code wrote most of the code, tests and documentation from my plan. I made the project and architecture decisions: incident response to keep it distinct from A3's personal assistant, LangGraph with Google ADK over A2A, guardrails enforced in code, the web dashboard as the only place to approve actions, OpenAI as the primary model, and a review before every merge.

## Verification

Every PR ran 666 unit tests and a dashboard test in CI. I tested the live stack after each phase, and ran 140 scored evaluation runs and eight attacks with guardrails off and on. Every merge was reviewed, and I rehearsed every video take live.

The checks caught real mistakes: wrong root causes in the plan's scenario table, my claim that S09 forced self-correction (OpenAI solved it first try), stale fields from the Modify form, and a misleading postmortem saved when my Mac slept mid-run. One attack, A3b, succeeded against qwen3 with guardrails off; with them on, G5 taint refused it.

## What I learned

I learned that getting an agent to complete a task is different from trusting its actions and explanations. What surprised me was how live runs exposed issues that passing tests hadn't caught. Next time, I'd check the scenarios and rehearse the full workflow earlier, because those checks changed what I could honestly claim about the system.

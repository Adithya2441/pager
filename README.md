# Pager

Autonomous incident-response system for a demo microservice stack. A Commander agent (LangGraph) and an Analyst agent (Google ADK) coordinate over the A2A protocol. They diagnose injected faults using agentic RAG over runbooks, verify and self-correct their fixes, and require human approval from a web dashboard before any risky action.

> Work in progress. CSCI-599 Agentic AI capstone (Fall 2026). See `PLAN.md`.

## Setup (dev)

```bash
brew install uv
uv sync
cp .env.example .env        # fill values; never commit .env
make test
```

Setup, run and deployment instructions and the **Capability-to-Code Map** are added as each phase lands.

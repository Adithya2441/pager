# DEVLOG

Raw daily notes. Source material for PROCESS_LOG.md, which Adithya writes personally.

## 2026-11-27 — P0 setup
- Installed uv 0.13.10 and Python 3.12.16 (3.14 is too new for the agent frameworks). Started Ollama.
- Pinned: langgraph 1.2.24, langgraph-checkpoint-postgres 3.2.1, google-adk 2.15.1, a2a-sdk 1.3.1, fastapi 0.165.0, litellm 1.109.1 (only releases older than 2 weeks are allowed, as a supply-chain guard).
- `common/llm.py`: one provider switch (openai | ollama | nim | gemini) for both LangGraph and ADK, with per-agent overrides.
- Spike `spikes/a2a_adk_spike.py`: an ADK agent served via `to_a2a`, called with an a2a-sdk client. Agent card discovered, task SUBMITTED→WORKING→COMPLETED, tool called, artifact returned (qwen3:14b, ~28 s).
  - Issue: a2a-sdk 1.x `create_client` is async, and the default httpx timeout is too short for a cold local model. Fixed with a 300 s client timeout.
  - Issue: qwen3 thinking text leaks into the A2A artifact. TODO: disable thinking for the local provider.
- Spike `spikes/langgraph_tool_smoke.py`: LangGraph tool call on qwen3:14b works (~21 s).
- AI tools: Claude Code (Opus 5.5) did the setup and spikes; plan in PLAN.md.

.PHONY: sync test lint spike-a2a spike-graph
sync:        ; uv sync
test:        ; uv run pytest -q -m "not live"
lint:        ; uv run ruff check .
spike-a2a:   ; uv run python -m spikes.a2a_adk_spike
spike-graph: ; uv run python -m spikes.langgraph_tool_smoke

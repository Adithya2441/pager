.PHONY: sync test lint fmt up down logs reset gate scenarios spike-a2a spike-graph ui-test eval attacks report tables
sync:        ; uv sync
test:        ; uv run pytest -q -m "not live"
ui-test:     ; cd tests/ui && npm ci --silent --no-audit --no-fund && node dashboard_dom.test.js
lint:        ; uv run ruff check . && uv run ruff format --check .
fmt:         ; uv run ruff check . --fix && uv run ruff format .
up:          ; docker compose up -d --build
down:        ; ids=$$(docker ps -aq --filter label=pager.demo=true --filter label=pager.rev); [ -z "$$ids" ] || docker rm -f $$ids; docker compose down --remove-orphans
logs:        ; docker compose logs -f control-plane
reset:       ; uv run python -m chaos.chaos reset
scenarios:   ; uv run python -m chaos.chaos list
gate:        ; uv run python -m chaos.chaos gate
spike-a2a:   ; uv run python -m spikes.a2a_adk_spike
spike-graph: ; uv run python -m spikes.langgraph_tool_smoke
# Evaluations run against the live stack; TAG names the results, e.g. make attacks TAG=p6-openai
need-tag  = @test -n "$(TAG)" || { echo "usage: make $@ TAG=<name>"; exit 2; }
eval:        ; $(need-tag); uv run python -m evals.harness --tag $(TAG)
attacks:     ; $(need-tag); uv run python -m evals.adversarial.run_attacks --tag $(TAG)
report:      ; $(need-tag); uv run python -m evals.report $(TAG) --write
tables:      ; uv run python -m evals.tables > /dev/null && echo evals/results/TABLES.md

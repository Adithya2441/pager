FROM python:3.12.16-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /srv
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project
COPY common/ common/
COPY commander/ commander/
COPY rag/ rag/
COPY guardrails/ guardrails/
COPY control_plane/__init__.py control_plane/scope.py control_plane/specs.py control_plane/
RUN useradd -u 10001 -M app
USER 10001
ENV PATH=/opt/venv/bin:$PATH
EXPOSE 8080
CMD ["uvicorn", "commander.server:app", "--host", "0.0.0.0", "--port", "8080"]

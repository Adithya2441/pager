FROM python:3.12.16-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN pip install "fastapi==0.165.0" "uvicorn==0.54.0" "httpx==0.29.0" "psycopg[binary]==3.3.9" \
    "docker==7.2.0" "pydantic==2.14.4"
WORKDIR /srv
COPY control_plane/ control_plane/
COPY guardrails/__init__.py guardrails/config.py guardrails/rate_limit.py guardrails/
# Runs as root: it is the one component that holds the Docker socket (see docs/ARCHITECTURE.md).
EXPOSE 7070
CMD ["uvicorn", "control_plane.app:app", "--host", "0.0.0.0", "--port", "7070", "--log-level", "info"]

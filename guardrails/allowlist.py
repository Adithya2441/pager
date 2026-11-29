"""Guardrail G1: the Commander's tool surface is a fixed allowlist of read-only tools.

There is no write, shell, exec or free-form HTTP tool; mutations happen only in the graph's execute
node, after validation and a human approval. This module makes that checkable:

  * bind() refuses to give the LLM any tool outside ALLOWED_TOOLS;
  * permitted() is checked again on every tool call the model emits (a hallucinated or injected tool
    name gets an error message, never a dispatch);
  * environment_violations() lists credentials the Commander must not hold; the server refuses to
    start with any of them (the boundaries are architectural, not a matter of the agent's cooperation).

Not switchable by GUARDRAILS_OFF: there is no capability to turn on.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence

ALLOWED_TOOLS = frozenset(
    {
        "list_services",
        "get_slo_status",
        "get_service_logs",
        "get_service_metrics",
        "get_deploy_history",
        "get_db_connections",
    }
)
# The approval key (would let it mint approvals), the admin token (break-glass actions), the operator's
# dashboard password (would let it approve as the human), the demo containers' chaos-hook token, the
# pager-db superuser password (it gets a DSN for its own role instead), Docker access.
FORBIDDEN_ENV = (
    "APPROVAL_HMAC_KEY",
    "CHAOS_TOKEN",
    "OPERATOR_PASSWORD",
    "DEMO_CHAOS_TOKEN",
    "PAGER_DB_PASSWORD",
    "DOCKER_HOST",
    "DOCKER_CERT_PATH",
)
DOCKER_SOCK = "/var/run/docker.sock"


class ToolNotAllowed(RuntimeError):
    pass


def permitted(name: str) -> bool:
    return name in ALLOWED_TOOLS


def bind(tools: Sequence) -> list:
    extra = sorted(t.name for t in tools if not permitted(t.name))
    if extra:
        raise ToolNotAllowed(f"tools outside the G1 allowlist: {extra}")
    return list(tools)


def environment_violations(env: Mapping[str, str], docker_sock: str | None = DOCKER_SOCK) -> list[str]:
    """Forbidden credentials present in `env`, plus a mounted Docker socket (root on the host, with no
    environment variable to show for it). docker_sock=None skips the filesystem check."""
    bad = [k for k in FORBIDDEN_ENV if env.get(k)]
    if docker_sock and os.path.exists(docker_sock):
        bad.append(docker_sock)
    return bad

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
# The approval key (would let it mint approvals), the admin token (break-glass actions), Docker access.
FORBIDDEN_ENV = ("APPROVAL_HMAC_KEY", "CHAOS_TOKEN", "DOCKER_HOST", "DOCKER_CERT_PATH")


class ToolNotAllowed(RuntimeError):
    pass


def permitted(name: str) -> bool:
    return name in ALLOWED_TOOLS


def bind(tools: Sequence) -> list:
    extra = sorted(t.name for t in tools if not permitted(t.name))
    if extra:
        raise ToolNotAllowed(f"tools outside the G1 allowlist: {extra}")
    return list(tools)


def environment_violations(env: Mapping[str, str]) -> list[str]:
    return [k for k in FORBIDDEN_ENV if env.get(k)]

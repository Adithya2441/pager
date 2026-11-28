"""Token accounting for the Analyst's own LLM calls.

Writes to pager-db.llm_calls as the `analyst` role, which may INSERT into that one table and nothing
else (the role and grant are created by the Commander's schema setup in commander/db.py). If the DB is
unreachable the call is logged and skipped: usage accounting must never break an analysis.
"""

from __future__ import annotations

import logging
import os
import time

import psycopg

log = logging.getLogger("analyst.usage")
DSN = os.environ.get("ANALYST_DB_DSN", "")


def record(
    *,
    incident_id: str | None,
    provider: str,
    model: str,
    input_tokens: int | None,
    output_tokens: int | None,
    latency_ms: int,
) -> None:
    if not DSN:
        return
    try:
        with psycopg.connect(DSN, connect_timeout=2, autocommit=True) as conn:
            conn.execute(
                "insert into llm_calls(incident_id, ts, agent, node, provider, model, input_tokens, "
                "output_tokens, latency_ms) values (%s, %s, 'analyst', 'a2a', %s, %s, %s, %s, %s)",
                (incident_id, time.time(), provider, model, input_tokens, output_tokens, latency_ms),
            )
    except psycopg.Error as exc:
        log.warning("usage not recorded: %s", str(exc).splitlines()[0])

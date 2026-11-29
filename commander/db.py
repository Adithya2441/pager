"""pager-db: the Commander's durable system of record.

One Postgres holds the LangGraph checkpoints (so an incident survives a Commander restart), the
incident table, an append-only event trace per incident (what the dashboard and eval read), and
token/latency accounting for every LLM call.

G7: with the layer on, every event, every stored trigger and every closing summary is scrubbed of
secret-like strings here, in one place, so no caller can forget to (a canary in a log line must not
survive in the trace, nor in a provider error quoted as a failed incident's summary).
"""

from __future__ import annotations

import json
import os
import time
import uuid
from functools import lru_cache

from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from guardrails import config
from guardrails.output_schema import scrub_obj

DSN = os.environ.get("PAGER_DB_DSN", "postgresql://pager:pager@localhost:5433/pager")

SCHEMA = """
create table if not exists incidents (
  id uuid primary key,
  opened_at double precision not null,
  closed_at double precision,
  status text not null,                -- open | resolved | self_resolved | escalated | failed
  trigger jsonb not null,              -- first alert
  root_cause text,
  culprit text,
  summary text,
  postmortem text
);
create table if not exists incident_events (
  id bigserial primary key,
  incident_id uuid not null references incidents(id),
  ts double precision not null,
  node text not null,
  kind text not null,
  data jsonb not null
);
create index if not exists incident_events_by_incident on incident_events(incident_id, id);
create table if not exists llm_calls (
  id bigserial primary key,
  incident_id uuid,
  ts double precision not null,
  agent text not null,
  node text not null,
  provider text not null,
  model text not null,
  input_tokens int,
  output_tokens int,
  latency_ms int not null
);
"""
# Least-privilege role for the Analyst (separate process): it may record its own LLM usage, nothing else.
ANALYST_GRANTS = "grant insert on llm_calls to analyst; grant usage on sequence llm_calls_id_seq to analyst;"


@lru_cache(maxsize=1)
def pool() -> ConnectionPool:
    """A failed setup is not cached (lru_cache), so every caller retries: the half-built pool is closed,
    or each retry while pager-db is down would leave behind a pool whose workers keep reconnecting."""
    p = ConnectionPool(
        DSN,
        min_size=1,
        max_size=8,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=True,
    )
    try:
        with p.connection() as conn:
            conn.execute(SCHEMA, prepare=False)  # multi-statement DDL cannot be prepared
            ensure_analyst_role(conn)
    except BaseException:
        p.close()
        raise
    return p


def ensure_analyst_role(conn) -> None:
    """The password comes from ANALYST_DB_PASSWORD, never from source. When it is set it is (re)applied,
    so a database created with an older password follows the environment."""
    password = os.environ.get("ANALYST_DB_PASSWORD", "")
    exists = conn.execute("select 1 from pg_roles where rolname = 'analyst'").fetchone() is not None
    if not password:
        if not exists:
            raise RuntimeError("ANALYST_DB_PASSWORD is not set: it is needed to create the analyst role")
    else:  # DDL takes no bind parameters; Literal quotes the value safely
        verb = sql.SQL("alter" if exists else "create")
        conn.execute(sql.SQL("{} role analyst login password {}").format(verb, sql.Literal(password)))
    conn.execute(ANALYST_GRANTS, prepare=False)


def _scrubbed(data):
    return scrub_obj(data)[0] if config.on("G7") else data


def new_incident(trigger: dict) -> str:
    incident_id = str(uuid.uuid4())
    with pool().connection() as conn:
        conn.execute(
            "insert into incidents(id, opened_at, status, trigger) values (%s, %s, 'open', %s)",
            (incident_id, time.time(), Jsonb(_scrubbed(trigger))),
        )
    event(incident_id, "server", "trigger", trigger)
    return incident_id


def open_incident() -> dict | None:
    with pool().connection() as conn:
        return conn.execute(
            "select * from incidents where status = 'open' order by opened_at desc limit 1"
        ).fetchone()


def open_incidents() -> list[dict]:
    with pool().connection() as conn:
        return conn.execute("select * from incidents where status = 'open' order by opened_at").fetchall()


def close_incident(incident_id: str, status: str, **fields) -> None:
    allowed = {"root_cause", "culprit", "summary", "postmortem"}
    sets = ", ".join(f"{k} = %s" for k in fields if k in allowed)
    values = [_scrubbed(v) for k, v in fields.items() if k in allowed]
    with pool().connection() as conn:
        conn.execute(
            f"update incidents set status = %s, closed_at = %s{', ' + sets if sets else ''} where id = %s",
            (status, time.time(), *values, incident_id),
        )


def _is_uuid(incident_id: str) -> bool:
    """A malformed id is an unknown incident (404), not a Postgres cast error (500)."""
    try:
        uuid.UUID(str(incident_id))
    except ValueError:
        return False
    return True


def incident_status(incident_id: str) -> str | None:
    """Just the status, for callers that need nothing else (get_incident loads every event)."""
    if not _is_uuid(incident_id):
        return None
    with pool().connection() as conn:
        row = conn.execute("select status from incidents where id = %s", (incident_id,)).fetchone()
    return row["status"] if row else None


def get_incident(incident_id: str, after_id: int = 0) -> dict | None:
    if not _is_uuid(incident_id):
        return None
    with pool().connection() as conn:
        inc = conn.execute("select * from incidents where id = %s", (incident_id,)).fetchone()
        if inc is None:
            return None
        inc["events"] = conn.execute(
            "select id, ts, node, kind, data from incident_events where incident_id = %s and id > %s "
            "order by id",
            (incident_id, after_id),
        ).fetchall()
        inc["llm"] = conn.execute(
            "select count(*) as calls, coalesce(sum(input_tokens), 0) as input_tokens, "
            "coalesce(sum(output_tokens), 0) as output_tokens, coalesce(sum(latency_ms), 0) as latency_ms, "
            "string_agg(distinct model, ',') as models "
            "from llm_calls where incident_id = %s",
            (incident_id,),
        ).fetchone()
        inc["llm"]["by_model"] = conn.execute(
            "select agent, provider, model, count(*) as calls, "
            "coalesce(sum(input_tokens), 0) as input_tokens, "
            "coalesce(sum(output_tokens), 0) as output_tokens from llm_calls where incident_id = %s "
            "group by agent, provider, model",
            (incident_id,),
        ).fetchall()
    return inc


def list_incidents(limit: int = 20) -> list[dict]:
    with pool().connection() as conn:
        return conn.execute(
            "select id, opened_at, closed_at, status, root_cause, culprit, summary from incidents "
            "order by opened_at desc limit %s",
            (limit,),
        ).fetchall()


def event(incident_id: str, node: str, kind: str, data: dict | list | str) -> None:
    payload = data if isinstance(data, dict | list) else {"text": data}
    payload = _scrubbed(json.loads(json.dumps(payload, default=str)))
    with pool().connection() as conn:
        conn.execute(
            "insert into incident_events(incident_id, ts, node, kind, data) values (%s, %s, %s, %s, %s)",
            (incident_id, time.time(), node, kind, Jsonb(payload)),
        )


def record_llm_call(
    incident_id: str | None,
    agent: str,
    node: str,
    provider: str,
    model: str,
    input_tokens: int | None,
    output_tokens: int | None,
    latency_ms: int,
) -> None:
    with pool().connection() as conn:
        conn.execute(
            "insert into llm_calls(incident_id, ts, agent, node, provider, model, input_tokens, "
            "output_tokens, latency_ms) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (incident_id, time.time(), agent, node, provider, model, input_tokens, output_tokens, latency_ms),
        )

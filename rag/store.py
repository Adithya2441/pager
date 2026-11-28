"""pgvector store for the corpus, in pager-db next to the checkpoints.

One row per section ("chunk"), id = "<doc>#<section-slug>". Hybrid search: cosine distance over
embeddings and Postgres full-text rank over the same rows, fused with reciprocal rank fusion (RRF).
The corpus is small (about a hundred sections), so exact search needs no ANN index.

Postgres full-text rank has no IDF, so words found in most sections ("service", "orders-api",
"restart") would dominate the keyword side. Query terms whose document frequency exceeds MAX_DF are
dropped from the keyword query; the vector side still sees the whole query.
"""

from __future__ import annotations

import time

from commander import db
from rag import embed

SCHEMA = f"""
create extension if not exists vector;
create table if not exists rag_chunks (
  id text primary key,                 -- doc#section
  doc text not null,
  section text not null,
  title text not null,
  heading text not null,
  kind text not null,                  -- runbook | postmortem
  source text not null,                -- corpus (in the repo) | learned (written back by Pager)
  incident_id uuid,                    -- learned rows: the incident that produced them
  services text[] not null default '{{}}',
  body text not null,
  content_hash text not null,
  embedding vector({embed.DIM}),       -- null when the embedder was down; keyword search still works
  embed_model text,
  created_at double precision not null,
  tsv tsvector generated always as (to_tsvector('english', title || ' ' || heading || ' ' || body)) stored
);
create index if not exists rag_chunks_tsv on rag_chunks using gin(tsv);
"""

RRF_K = 60  # standard RRF constant: rank r contributes 1 / (RRF_K + r)
CANDIDATES = 20  # per retriever, before fusion
MAX_DF = 0.3  # keyword side ignores query terms that occur in more than 30% of sections

_ready = False


def ensure_schema() -> None:
    global _ready
    if _ready:
        return
    with db.pool().connection() as conn:
        conn.execute(SCHEMA, prepare=False)
    _ready = True


def upsert(rows: list[dict]) -> None:
    ensure_schema()
    if not rows:
        return
    with db.pool().connection() as conn, conn.cursor() as cur:
        cur.executemany(
            "insert into rag_chunks(id, doc, section, title, heading, kind, source, incident_id, "
            "services, body, content_hash, embedding, embed_model, created_at) values "
            "(%(id)s, %(doc)s, %(section)s, %(title)s, %(heading)s, %(kind)s, %(source)s, "
            "%(incident_id)s, %(services)s, %(body)s, %(content_hash)s, %(embedding)s::vector, "
            "%(embed_model)s, %(created_at)s) "
            "on conflict (id) do update set doc = excluded.doc, section = excluded.section, "
            "title = excluded.title, heading = excluded.heading, kind = excluded.kind, "
            "source = excluded.source, incident_id = excluded.incident_id, services = excluded.services, "
            "body = excluded.body, content_hash = excluded.content_hash, embedding = excluded.embedding, "
            "embed_model = excluded.embed_model",
            [{"incident_id": None, "created_at": time.time(), **r} for r in rows],
        )


def existing(source: str) -> dict[str, dict]:
    """id -> {content_hash, embed_model, has_embedding} for one source."""
    ensure_schema()
    with db.pool().connection() as conn:
        rows = conn.execute(
            "select id, content_hash, embed_model, embedding is not null as has_embedding "
            "from rag_chunks where source = %s",
            (source,),
        ).fetchall()
    return {r["id"]: r for r in rows}


def delete(ids: list[str]) -> int:
    if not ids:
        return 0
    ensure_schema()
    with db.pool().connection() as conn:
        return conn.execute("delete from rag_chunks where id = any(%s)", (ids,)).rowcount


def delete_source(source: str) -> int:
    ensure_schema()
    with db.pool().connection() as conn:
        return conn.execute("delete from rag_chunks where source = %s", (source,)).rowcount


def count() -> dict[str, int]:
    ensure_schema()
    with db.pool().connection() as conn:
        rows = conn.execute("select source, kind, count(*) as n from rag_chunks group by 1, 2").fetchall()
    return {f"{r['source']}/{r['kind']}": r["n"] for r in rows}


def search(text: str, vec: list[float] | None, *, k: int, exclude: list[str] = ()) -> list[dict]:
    """Hybrid search. vec=None -> keyword only (embedder down)."""
    ensure_schema()
    params = {
        "vec": embed.literal(vec) if vec else None,
        "model": embed.model_name(),
        "text": text,
        "max_df": MAX_DF,
        "exclude": list(exclude),
        "n": CANDIDATES,
        "k": k,
        "rrf": RRF_K,
    }
    sql = """
    with v as (
      select id, row_number() over (order by embedding <=> %(vec)s::vector) as r
      from rag_chunks
      where %(vec)s::vector is not null and embedding is not null and embed_model = %(model)s
        and not (id = any(%(exclude)s))
      order by embedding <=> %(vec)s::vector limit %(n)s
    ), df as (
      select word, ndoc from ts_stat('select tsv from rag_chunks')
    ), terms as (  -- query lexemes (stemmed like the index), minus the corpus-wide common ones
      select l from unnest(tsvector_to_array(to_tsvector('english', %(text)s))) as l
      where coalesce((select ndoc from df where df.word = l), 0)
            <= %(max_df)s * (select count(*) from rag_chunks)
    ), q as (  -- OR of quoted lexemes: the text never reaches tsquery syntax unquoted
      select coalesce(string_agg(quote_literal(l), ' | '), '')::tsquery as tq from terms
    ), kw as (
      select id, row_number() over (order by ts_rank_cd(tsv, q.tq, 1) desc) as r
      from rag_chunks, q
      where tsv @@ q.tq and not (id = any(%(exclude)s))
      order by ts_rank_cd(tsv, q.tq, 1) desc limit %(n)s
    )
    select c.id, c.doc, c.section, c.title, c.heading, c.kind, c.source, c.incident_id, c.body,
           v.r as vec_rank, kw.r as kw_rank,
           coalesce(1.0 / (%(rrf)s + v.r), 0) + coalesce(1.0 / (%(rrf)s + kw.r), 0) as score
    from rag_chunks c left join v on v.id = c.id left join kw on kw.id = c.id
    where v.id is not null or kw.id is not null
    order by score desc, c.id limit %(k)s
    """
    with db.pool().connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    for r in rows:
        r["score"] = round(float(r["score"]), 5)
        r["incident_id"] = str(r["incident_id"]) if r["incident_id"] else None
    return rows

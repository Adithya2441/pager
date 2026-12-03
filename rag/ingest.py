"""Load the Markdown corpus into pgvector.

Each file has YAML front matter (title, kind, services, tags) and "## " sections; each section is one
chunk. Sync is idempotent: unchanged sections are skipped, edited ones re-embedded, deleted ones
removed. Learned postmortems (written back by the Commander) are never touched by a sync.

  uv run python -m rag.ingest                  # sync the repo corpus
  make forget-learned  # also forget postmortems written back by Pager (loads .env on the host)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import yaml

from rag import embed, store

CORPUS = Path(__file__).parent / "corpus"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def parse(text: str) -> tuple[dict, list[tuple[str, str]]]:
    """(front matter, [(heading, body), ...]). Text before the first '## ' heading is ignored."""
    meta: dict = {}
    if text.startswith("---\n"):
        head, _, text = text[4:].partition("\n---\n")
        meta = yaml.safe_load(head) or {}
    sections = []
    for part in re.split(r"^## ", text, flags=re.M)[1:]:
        heading, _, body = part.partition("\n")
        if body.strip():
            sections.append((heading.strip(), body.strip()))
    return meta, sections


def chunks(doc: str, meta: dict, sections: list[tuple[str, str]], *, source: str) -> list[dict]:
    model = embed.model_name()
    out = []
    for heading, body in sections:
        title = str(meta.get("title", doc))
        h = hashlib.sha256(f"{title}\n{heading}\n{body}\n{model}".encode()).hexdigest()[:16]
        out.append(
            {
                "id": f"{doc}#{slug(heading)}",
                "doc": doc,
                "section": slug(heading),
                "title": title,
                "heading": heading,
                "kind": str(meta.get("kind", "runbook")),
                "source": source,
                "services": [str(s) for s in meta.get("services", [])],
                "body": body,
                "content_hash": h,
            }
        )
    return out


def corpus_chunks(root: Path = CORPUS) -> list[dict]:
    out = []
    for path in sorted(root.rglob("*.md")):
        meta, sections = parse(path.read_text())
        out += chunks(path.stem, meta, sections, source="corpus")
    return out


def embed_text(c: dict) -> str:
    return f"{c['title']}\n{c['heading']}\n{c['body']}"


def with_embeddings(rows: list[dict]) -> tuple[list[dict], str | None]:
    """Attach embeddings; on failure keep the rows (keyword-searchable) and report the error."""
    try:
        vecs = embed.embed([embed_text(r) for r in rows], "document")
    except embed.EmbedError as exc:
        return [{**r, "embedding": None, "embed_model": None} for r in rows], str(exc)
    return [
        {**r, "embedding": embed.literal(v), "embed_model": embed.model_name()}
        for r, v in zip(rows, vecs, strict=True)
    ], None


def sync(root: Path = CORPUS) -> dict:
    rows = corpus_chunks(root)
    have = store.existing("corpus")
    todo = [
        r
        for r in rows
        if r["id"] not in have
        or have[r["id"]]["content_hash"] != r["content_hash"]
        or not have[r["id"]]["has_embedding"]
    ]
    removed = store.delete([i for i in have if i not in {r["id"] for r in rows}])
    error = None
    for i in range(0, len(todo), 32):  # batches keep each embed call small
        batch, err = with_embeddings(todo[i : i + 32])
        error = error or err
        store.upsert(batch)
    return {
        "sections": len(rows),
        "updated": len(todo),
        "removed": removed,
        "embed_error": error,
        "counts": store.count(),
    }


def reset_learned() -> int:
    return store.delete_source("learned")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="rag.ingest")
    ap.add_argument("--reset-learned", action="store_true")
    a = ap.parse_args(argv)
    if a.reset_learned:
        print(json.dumps({"learned_removed": reset_learned()}))
    print(json.dumps(sync()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

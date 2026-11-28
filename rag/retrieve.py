"""One retrieval round: embed the query, hybrid search, report how it was done."""

from __future__ import annotations

from rag import embed, store


def retrieve(query: str, *, k: int = 4, exclude: list[str] = ()) -> dict:
    """Never raises for an embedder outage: falls back to keyword search and says so."""
    vec, error = None, None
    try:
        vec = embed.embed([query], "query")[0]
    except embed.EmbedError as exc:
        error = str(exc)
    results = store.search(query, vec, k=k, exclude=list(exclude))
    return {"mode": "hybrid" if vec else "keyword", "embed_error": error, "results": results}

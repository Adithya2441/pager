"""Embeddings for the runbook and postmortem corpus.

Local by default: Ollama nomic-embed-text (768 dims), so the corpus and incident queries never leave the
machine and cost nothing. OpenAI text-embedding-3-small, truncated to the same 768 dims, is the
alternative. The embedding model is independent of the chat model, so provider comparisons (OpenAI vs
Ollama for reasoning) all retrieve from the same index.
"""

from __future__ import annotations

import os
from typing import Literal

import httpx

DIM = 768
PROVIDER = os.environ.get("EMBED_PROVIDER", "ollama").lower()
OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
TIMEOUT_S = float(os.environ.get("EMBED_TIMEOUT_S", "30"))

# nomic-embed-text is trained with task prefixes; documents and queries are embedded differently.
_NOMIC_PREFIX = {"document": "search_document: ", "query": "search_query: "}


class EmbedError(RuntimeError):
    """The embedding backend is unavailable. Callers fall back to keyword search."""


def model_name() -> str:
    if PROVIDER == "openai":
        return os.environ.get("EMBED_MODEL", "text-embedding-3-small")
    return os.environ.get("EMBED_MODEL", "nomic-embed-text")


def embed(texts: list[str], kind: Literal["document", "query"]) -> list[list[float]]:
    if not texts:
        return []
    try:
        if PROVIDER == "openai":
            vecs = _openai(texts)
        else:
            vecs = _ollama([_NOMIC_PREFIX[kind] + t for t in texts])
    except (httpx.HTTPError, OSError, KeyError, ValueError) as exc:
        raise EmbedError(f"{PROVIDER}/{model_name()}: {type(exc).__name__}") from exc
    if len(vecs) != len(texts) or any(len(v) != DIM for v in vecs):
        raise EmbedError(f"{PROVIDER}/{model_name()}: expected {len(texts)} vectors of {DIM} dims")
    return vecs


def _ollama(texts: list[str]) -> list[list[float]]:
    r = httpx.post(f"{OLLAMA_URL}/api/embed", json={"model": model_name(), "input": texts}, timeout=TIMEOUT_S)
    r.raise_for_status()
    return r.json()["embeddings"]


def _openai(texts: list[str]) -> list[list[float]]:
    from openai import OpenAI, OpenAIError

    try:
        resp = OpenAI(timeout=TIMEOUT_S).embeddings.create(model=model_name(), input=texts, dimensions=DIM)
    except OpenAIError as exc:
        raise ValueError(type(exc).__name__) from exc
    return [d.embedding for d in resp.data]


def literal(vec: list[float]) -> str:
    """pgvector text form; passed as a parameter and cast with ::vector (no per-connection adapter)."""
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"

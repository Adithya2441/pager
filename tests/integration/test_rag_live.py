"""RAG against the real pager-db and embedder: sync, hybrid search, write-back and retrieval of memory.

Needs pager-db (`make up`) and Ollama with nomic-embed-text. Marked live, so CI skips it.
"""

import os
import uuid

import pytest

from rag import ingest, store, writeback
from rag.retrieve import retrieve

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("PAGER_LIVE") != "1", reason="live stack test; set PAGER_LIVE=1"),
]


def test_sync_is_idempotent():
    ingest.sync()
    again = ingest.sync()
    assert again["updated"] == 0 and again["embed_error"] is None
    assert again["counts"]["corpus/runbook"] >= 47


def test_cause_query_finds_the_config_runbook():
    out = retrieve("DB_HOST misconfigured, hostname does not resolve; how to fix", k=3)
    assert out["mode"] == "hybrid"
    assert any(r["doc"] == "rb-config-change" for r in out["results"])


def test_exclude_surfaces_new_sections():
    first = [r["id"] for r in retrieve("payments worker pool saturated", k=3)["results"]]
    second = [r["id"] for r in retrieve("payments worker pool saturated", k=3, exclude=first)["results"]]
    assert second and not set(first) & set(second)


def test_written_back_postmortem_is_retrievable():
    incident_id = str(uuid.uuid4())
    pm = {
        "title": "zebra-cache regression on orders-api",
        "summary": "A zebra-cache regression in orders-api broke checkouts.",
        "timeline": ["deploy", "rollback"],
        "root_cause": "bad_deploy",
        "culprit": "orders-api",
        "resolution": "Rolled back orders-api.",
        "what_went_wrong_in_the_response": "",
        "follow_ups": [],
    }
    out = writeback.write(pm, incident_id=incident_id, status="resolved")
    try:
        assert out["written"]
        hits = retrieve("zebra-cache regression orders-api", k=3)["results"]
        assert hits[0]["source"] == "learned" and hits[0]["incident_id"] == incident_id
    finally:
        store.delete(out.get("sections", []))


def test_common_terms_do_not_dominate_keyword_rank():
    """'orders-api' appears in most sections; without DF filtering, timelines outranked the runbook."""
    top = retrieve("orders-api DB_HOST wrong hostname", k=2)["results"]
    assert top[0]["doc"] == "rb-config-change"


def test_tsquery_syntax_in_the_query_is_inert():
    out = retrieve("x') | !& <-> drop table rag_chunks; ''", k=2)
    assert out["results"] is not None and store.count()["corpus/runbook"] >= 47

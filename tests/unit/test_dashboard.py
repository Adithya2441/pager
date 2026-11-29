"""Dashboard: operator auth, CSRF guard, token minting for approve/modify, deny needs a reason."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from control_plane import approvals
from dashboard import app as dash

KEY = "k" * 40
PASSWORD = "correct-horse-battery"
CARD_ACTION = {"action": "scale", "service": "frontend", "replicas": 2}
PENDING = {"approval_id": "a1", "card": {"action": CARD_ACTION}}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("APPROVAL_HMAC_KEY", KEY)
    monkeypatch.setenv("OPERATOR_USER", "oncall")
    monkeypatch.setenv("OPERATOR_PASSWORD", PASSWORD)
    sent = []

    async def fake_get(base, path, **params):
        assert path.endswith("/approval")
        return {"pending": PENDING}

    async def fake_post(base, path, body):
        sent.append(body)
        return httpx.Response(202, json={"accepted": True})

    monkeypatch.setattr(dash, "_get", fake_get)
    monkeypatch.setattr(dash, "_post", fake_post)
    c = TestClient(dash.app)
    c.auth = ("oncall", PASSWORD)
    return c, sent


H = {"X-Pager-CSRF": "1"}


def _decide(c, body, headers=H):
    return c.post("/api/incidents/i1/decide", json={"approval_id": "a1", **body}, headers=headers)


def test_every_page_needs_the_operator(client, monkeypatch):
    c, _ = client
    assert TestClient(dash.app).get("/").status_code == 401
    assert TestClient(dash.app).get("/", auth=("oncall", "wrong")).status_code == 401
    monkeypatch.setenv("OPERATOR_PASSWORD", "")
    assert c.get("/").status_code == 503  # no password configured -> closed, not open


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_no_api_schema_is_served_even_to_the_operator(client, path):
    c, _ = client
    assert c.get(path).status_code == 404


def test_decisions_need_the_csrf_header_and_same_origin(client):
    c, sent = client
    assert _decide(c, {"decision": "approve"}, headers={}).status_code == 403
    cross = {**H, "Origin": "https://evil.example"}
    assert _decide(c, {"decision": "approve"}, headers=cross).status_code == 403
    assert not sent


def test_approve_mints_a_token_for_the_cards_action(client):
    c, sent = client
    assert _decide(c, {"decision": "approve"}).status_code == 200
    claims = approvals.verify(sent[0]["token"], key=KEY.encode(), action=CARD_ACTION)
    assert claims["by"] == "oncall" and claims["iid"] == "i1" and claims["aid"] == "a1"


def test_modify_mints_for_the_edited_action_only(client):
    c, sent = client
    edited = {"action": "scale", "service": "frontend", "replicas": 3}
    assert _decide(c, {"decision": "modify", "note": "3x spike", "action": edited}).status_code == 200
    tok = sent[0]["token"]
    approvals.verify(tok, key=KEY.encode(), action=edited)
    with pytest.raises(approvals.ApprovalError):
        approvals.verify(tok, key=KEY.encode(), action=CARD_ACTION)


def test_deny_needs_a_reason_and_carries_no_token(client):
    c, sent = client
    assert _decide(c, {"decision": "deny"}).status_code == 422
    assert _decide(c, {"decision": "deny", "note": "change freeze"}).status_code == 200
    assert "token" not in sent[0] and sent[0]["note"] == "change freeze"


def test_stale_approval_is_refused(client):
    c, sent = client
    r = c.post("/api/incidents/i1/decide", json={"approval_id": "old", "decision": "approve"}, headers=H)
    assert r.status_code == 409 and not sent


def test_page_never_renders_trace_data_as_html():
    """Trace text comes from logs and model output; the page must only ever use textContent."""
    page = (dash.STATIC / "index.html").read_text()
    assert "innerHTML" not in page and "insertAdjacentHTML" not in page and "document.write" not in page


def test_modify_cannot_set_fields_the_commander_would_drop(client):
    c, sent = client
    edit = {"action": "rollback", "service": "payments-api", "to_rev": 3}
    r = _decide(c, {"decision": "modify", "note": "older rev", "action": edit})
    assert r.status_code == 422 and "to_rev" in r.text and not sent

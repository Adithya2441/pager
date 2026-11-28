"""Approval tokens (guardrail G3): proof that a human approved one exact action.

The dashboard mints a token when the on-call human clicks Approve (or Modify); the control plane
verifies it on POST /actions. The HMAC key lives only in those two processes. The Commander carries the
token from the dashboard to the control plane but cannot mint, alter or reuse one, so no prompt
injection, poisoned runbook or compromised agent can authorize a change by itself.

  token = b64url(claims JSON) "." b64url(HMAC-SHA256(key, first part))
  claims = {v, iid (incident), aid (approval request), act (canonical action), by, iat, exp, n (nonce)}

Binding: the token is valid only for the canonical form of the action it names, before `exp`, and its
nonce is single-use (the control plane records it; a replay of the same action returns the recorded
result instead of acting twice).

Standard library only: imported by the control plane and the dashboard, never by the Commander.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

KEY_ENV = "APPROVAL_HMAC_KEY"
TTL_S = 300
ACTION_FIELDS = ("action", "service", "key", "value", "replicas", "to_rev")
INT_FIELDS = {"replicas", "to_rev"}


class ApprovalError(ValueError):
    """The token is missing, forged, expired, or for a different action."""


def key_from_env() -> bytes | None:
    """The key, or None (fail closed) if it is short or looks like template text rather than a secret.
    A real incident: .env once held the .env.example comment as the "key", which is public text."""
    k = os.environ.get(KEY_ENV, "")
    if len(k) < 32 or k.startswith("#") or any(c.isspace() for c in k):
        return None
    return k.encode()


def canonical(action: dict) -> dict:
    """The fields that define what is executed; types normalized so 2 and "2" bind the same way."""
    out = {}
    for f in ACTION_FIELDS:
        v = action.get(f)
        if v is None:
            continue
        out[f] = int(v) if f in INT_FIELDS else str(v)
    return out


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(key: bytes, body: str) -> str:
    return _b64(hmac.new(key, body.encode(), hashlib.sha256).digest())


def mint(
    *,
    key: bytes,
    incident_id: str,
    approval_id: str,
    action: dict,
    by: str,
    ttl_s: int = TTL_S,
    now: float | None = None,
) -> str:
    now = time.time() if now is None else now
    claims = {
        "v": 1,
        "iid": incident_id,
        "aid": approval_id,
        "act": canonical(action),
        "by": by[:64],
        "iat": int(now),
        "exp": int(now + ttl_s),
        "n": secrets.token_hex(16),
    }
    body = _b64(json.dumps(claims, sort_keys=True, separators=(",", ":")).encode())
    return f"{body}.{_sign(key, body)}"


def verify(
    token: str, *, key: bytes, action: dict, now: float | None = None, check_expiry: bool = True
) -> dict:
    """Return the claims, or raise ApprovalError. Signature is checked before anything is parsed.
    check_expiry=False lets the control plane look up a replay first: an already-executed approval
    returns its recorded result even after the token has expired; a new one must still be fresh."""
    if not token or token.count(".") != 1:
        raise ApprovalError("approval token required")
    body, sig = token.split(".")
    if not hmac.compare_digest(sig, _sign(key, body)):
        raise ApprovalError("approval token signature invalid")
    try:
        claims = json.loads(_unb64(body))
    except ValueError:
        raise ApprovalError("approval token malformed") from None
    now = time.time() if now is None else now
    if claims.get("v") != 1:
        raise ApprovalError("approval token version unsupported")
    if claims.get("act") != canonical(action):
        raise ApprovalError("approval token is for a different action")
    if check_expiry and expired(claims, now):
        raise ApprovalError("approval token expired")
    return claims


def expired(claims: dict, now: float | None = None) -> bool:
    return (time.time() if now is None else now) > claims.get("exp", 0)

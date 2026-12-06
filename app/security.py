"""Play link tokens: HMAC-SHA256 signed, short lived, no server side state."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def sign_play_token(
    secret: str,
    *,
    episode_id: str,
    site_id: str,
    ttl_seconds: int,
    now: int | None = None,
) -> tuple[str, int]:
    """Return (token, expires_at_epoch_seconds)."""
    issued_at = int(now if now is not None else time.time())
    expires_at = issued_at + ttl_seconds
    payload = {"e": episode_id, "s": site_id, "iat": issued_at, "exp": expires_at}
    body = _b64e(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64e(signature)}", expires_at


def verify_play_token(secret: str, token: str, *, now: int | None = None) -> dict[str, Any] | None:
    """Return the payload when the token is authentic and unexpired, else None."""
    try:
        body, signature = token.split(".", 1)
        expected = _b64e(hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest())
    except (ValueError, TypeError):
        return None
    if not hmac.compare_digest(expected, signature):
        return None
    try:
        payload = json.loads(_b64d(body).decode("utf-8"))
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    current = int(now if now is not None else time.time())
    if int(payload.get("exp", 0) or 0) <= current:
        return None
    return payload


"""Signed preview links for unpublished trips (platform tests 25/11 #1.5).

The admin asks GET /trips/{id}/preview-link (staff only) and gets a token
valid for a few days; the public trip detail endpoint accepts
``?preview=<token>`` and then also returns a draft / private trip. The token
is an HMAC (SECRET_KEY) over the trip id and the expiry, so it can't be forged
or reused for another trip, and it stops working when it expires.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time
from typing import Optional

from .config import settings

DEFAULT_TTL_SECONDS = 7 * 24 * 3600


def _sign(trip_id: str, expires: int) -> str:
    key = (settings.SECRET_KEY or "").encode("utf-8")
    msg = f"trip-preview:{trip_id}:{expires}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def make_preview_token(trip_id: str, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> tuple[str, int]:
    expires = int(time.time()) + max(60, int(ttl_seconds))
    payload = base64.urlsafe_b64encode(f"{trip_id}:{expires}".encode("utf-8")).decode("ascii").rstrip("=")
    return f"{payload}.{_sign(trip_id, expires)}", expires


def verify_preview_token(token: Optional[str]) -> Optional[str]:
    """Trip id the token was issued for, or None (bad signature / expired)."""
    if not token or "." not in token:
        return None
    payload, _, signature = token.partition(".")
    try:
        padded = payload + "=" * (-len(payload) % 4)
        trip_id, _, exp = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8").rpartition(":")
        expires = int(exp)
    except Exception:  # noqa: BLE001 — malformed token
        return None
    if not trip_id or expires < int(time.time()):
        return None
    if not hmac.compare_digest(_sign(trip_id, expires), signature):
        return None
    return trip_id

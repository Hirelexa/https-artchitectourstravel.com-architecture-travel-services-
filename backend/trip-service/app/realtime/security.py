"""HMAC-SHA256 signing/verification for cross-service webhook delivery. Same
shared secret and scheme as we_travel_service/app/realtime/security.py and
tours_service/app/realtime/security.py — all three services must agree on it."""
import hashlib
import hmac
import os

WEBHOOK_SHARED_SECRET = os.getenv("WEBHOOK_SHARED_SECRET", "dev-webhook-shared-secret-change-me")


def sign(payload: bytes) -> str:
    return hmac.new(WEBHOOK_SHARED_SECRET.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def verify(payload: bytes, signature: str) -> bool:
    if not signature:
        return False
    return hmac.compare_digest(sign(payload), signature)

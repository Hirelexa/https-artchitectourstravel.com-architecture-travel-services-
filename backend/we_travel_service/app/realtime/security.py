"""HMAC-SHA256 signing/verification for cross-service webhook delivery.

Mirrors the approach already used for Stripe webhooks in
`app/integrations/stripe.py` (`StripeClient.construct_webhook_event`), but with a
shared secret configured for our own three services instead of Stripe's.
"""
import hashlib
import hmac

from ..config import settings


def sign(payload: bytes) -> str:
    secret = settings.WEBHOOK_SHARED_SECRET.encode("utf-8")
    return hmac.new(secret, payload, hashlib.sha256).hexdigest()


def verify(payload: bytes, signature: str) -> bool:
    if not signature:
        return False
    expected = sign(payload)
    return hmac.compare_digest(expected, signature)

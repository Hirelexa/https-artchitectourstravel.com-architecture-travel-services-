# cf261126 payments
"""Server-side enforcement of the admin payment-method switches (client feedback 26/11).

Admin → Payments → Payment methods stores one on/off switch per method in
``we_travel.company_settings`` (see ``payment_settings``). The public sites hide a
disabled method, and the checkout endpoints refuse it with a 400 here, so a stale
page or a hand-made request can't use a method the team has switched off.

Only the switch is checked. "Not configured" (missing gateway credentials) keeps
its existing per-endpoint behaviour (e.g. PayPal → 503 in public bookings).
"""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

PAYPAL = "paypal"
STRIPE = "stripe"
OPENBANKING = "openbanking"
BANK_TRANSFER = "bank_transfer"

_SWITCH_FIELD = {
    PAYPAL: "paypal_enabled",
    STRIPE: "stripe_enabled",
    OPENBANKING: "openbanking_enabled",
    BANK_TRANSFER: "bank_transfer_enabled",
}

_LABEL = {
    PAYPAL: "PayPal",
    STRIPE: "Card payment",
    OPENBANKING: "Instant bank payment",
    BANK_TRANSFER: "Bank transfer",
}

# payment_method strings the public checkouts send, by method.
_PAYPAL_VALUES = {"paypal"}
_STRIPE_VALUES = {"card", "stripe", "stripe_checkout"}
_OPENBANKING_VALUES = {"openbank", "openbanking"}
_BANK_TRANSFER_VALUES = {"bank", "bank_transfer", "transfer", "wire"}


def classify(payment_method: Optional[str]) -> Optional[str]:
    """Which admin switch governs a checkout ``payment_method`` value, or None
    for a value no switch covers."""
    value = (payment_method or "").strip().lower()
    if value in _PAYPAL_VALUES:
        return PAYPAL
    if value in _STRIPE_VALUES:
        return STRIPE
    if value in _OPENBANKING_VALUES:
        return OPENBANKING
    if value in _BANK_TRANSFER_VALUES:
        return BANK_TRANSFER
    return None


def is_enabled(db: Session, method: str) -> bool:
    """The admin switch for ``method``. No settings row / NULL column = on,
    the same default ``payment_settings`` reports."""
    from . import payment_settings

    field = _SWITCH_FIELD.get(method)
    if field is None:
        return True
    row = payment_settings.get_row(db)
    value = getattr(row, field, None) if row is not None else None
    return True if value is None else bool(value)


def ensure_enabled(db: Session, payment_method: Optional[str]) -> Optional[str]:
    """Raise 400 when the method behind ``payment_method`` is switched off.
    Returns the method key (or None when no switch applies)."""
    method = classify(payment_method)
    if method is not None and not is_enabled(db, method):
        raise HTTPException(
            status_code=400,
            detail=f"{_LABEL[method]} is not available right now. Please choose another payment method.",
        )
    return method

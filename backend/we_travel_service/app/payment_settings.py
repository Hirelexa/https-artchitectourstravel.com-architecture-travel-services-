"""Payment methods administration (client feedback 26/11).

One row in we_travel.company_settings holds the on/off switch of every payment
method plus the bank-transfer receiving account. Gateway secrets never live
here: they stay in env vars (config.py) and are only reported as
``configured: true/false``.

A card / PayPal / Open Banking gateway is offered to customers only when its
switch is on AND its credentials are configured. Bank transfer depends on its
switch only: when the bank details are not entered yet the public sites still
take the booking and say the team will send the details by email. Bank details
are never seeded or invented here.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from . import models
from .config import settings

_BOOL_FIELDS = ("paypal_enabled", "stripe_enabled", "openbanking_enabled", "bank_transfer_enabled")
_TEXT_LIMITS = {
    "bank_account_holder": 200,
    "bank_iban": 64,
    "bank_swift": 32,
    "bank_name": 200,
    "bank_transfer_instructions": 4000,
}


def gateway_status() -> dict:
    """Whether each gateway's env credentials are present. No secret values."""
    try:
        from .integrations.globalpay_openbanking import GlobalPayOpenBankingClient

        openbanking = bool(GlobalPayOpenBankingClient.is_configured())
    except Exception:  # noqa: BLE001 — import problems mean "not usable"
        openbanking = bool(
            settings.BANK_PAY_APP_ID and settings.BANK_PAY_APP_KEY
            and settings.BANK_PAY_PAYEE_IBAN and settings.BANK_PAY_PAYEE_NAME
        )
    return {
        "paypal": {
            "configured": bool(settings.PAYPAL_CLIENT_ID and settings.PAYPAL_CLIENT_SECRET),
            "mode": settings.PAYPAL_MODE or None,
        },
        "stripe": {"configured": bool(settings.STRIPE_SECRET_KEY), "mode": None},
        "openbanking": {"configured": openbanking, "mode": settings.BANK_PAY_MODE or None},
    }


def get_row(db: Session) -> Optional[models.CompanySettings]:
    return db.query(models.CompanySettings).order_by(models.CompanySettings.created_at.asc()).first()


def get_or_create_row(db: Session) -> models.CompanySettings:
    """The single company_settings row, created empty on first use. Bank
    details are left NULL: only an admin enters them."""
    row = get_row(db)
    if row is None:
        row = models.CompanySettings(
            paypal_enabled=True,
            stripe_enabled=True,
            openbanking_enabled=True,
            bank_transfer_enabled=True,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def _flag(row: Optional[models.CompanySettings], field: str) -> bool:
    value = getattr(row, field, None) if row is not None else None
    return True if value is None else bool(value)


def _text(row: Optional[models.CompanySettings], field: str) -> Optional[str]:
    value = getattr(row, field, None) if row is not None else None
    value = (value or "").strip()
    return value or None


def _bank_details_configured(row: Optional[models.CompanySettings]) -> bool:
    return bool(_text(row, "bank_account_holder") and _text(row, "bank_iban"))


def admin_view(row: Optional[models.CompanySettings]) -> dict:
    return {
        **{f: _flag(row, f) for f in _BOOL_FIELDS},
        **{f: _text(row, f) for f in _TEXT_LIMITS},
        "bank_details_configured": _bank_details_configured(row),
        "gateways": gateway_status(),
        "updated_at": (getattr(row, "updated_at", None) or getattr(row, "created_at", None)) if row is not None else None,
    }


def public_view(row: Optional[models.CompanySettings]) -> dict:
    gw = gateway_status()
    return {
        "paypal_enabled": _flag(row, "paypal_enabled") and gw["paypal"]["configured"],
        "stripe_enabled": _flag(row, "stripe_enabled") and gw["stripe"]["configured"],
        "openbanking_enabled": _flag(row, "openbanking_enabled") and gw["openbanking"]["configured"],
        "bank_transfer_enabled": _flag(row, "bank_transfer_enabled"),
        "bank_details_configured": _bank_details_configured(row),
        **{f: _text(row, f) for f in _TEXT_LIMITS},
    }


def update(db: Session, data: dict) -> models.CompanySettings:
    """Apply a partial update (only keys present in ``data``)."""
    row = get_or_create_row(db)
    for field in _BOOL_FIELDS:
        if data.get(field) is not None:
            setattr(row, field, bool(data[field]))
    for field, limit in _TEXT_LIMITS.items():
        if field in data and data[field] is not None:
            value = str(data[field]).strip()[:limit]
            setattr(row, field, value or None)
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return row

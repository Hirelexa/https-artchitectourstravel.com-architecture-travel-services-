"""Pricing rules for the voluntary "Save Carbon CO2" contribution.

Pure pricing tests: no database is touched (no discount code is used and the trip
config is an in-memory object). Run from the repo root:

    python -m pytest backend/we_travel_service/tests/test_mot_co2_offset.py
"""
import os
from datetime import date, timedelta

import pytest

# db_config refuses to import without credentials; these tests never connect.
os.environ.setdefault("DB_USER", "test")
os.environ.setdefault("DB_PASSWORD", "test")

from pydantic import ValidationError  # noqa: E402

from backend.we_travel_service.app import mot_service as svc  # noqa: E402
from backend.we_travel_service.app import models  # noqa: E402
from backend.we_travel_service.app import schemas as S  # noqa: E402


def _cfg(deposit_pp: float = 100.0) -> models.MOTTripConfig:
    return models.MOTTripConfig(
        id="cfg", slug="t", title="T", currency="EUR", starting_price=1000.0,
        min_pax=1, max_pax=10, deposit_per_person=deposit_pp,
        booking_lead_days=0, duration_flex_days=0,
        addons=[],
    )


def _req(**kw) -> S.MOTQuoteRequest:
    base = dict(slug="t", start_date=date.today() + timedelta(days=90), num_pax=2)
    base.update(kw)
    return S.MOTQuoteRequest(**base)


def _quote(**kw):
    return svc.compute_quote(None, _cfg(), _req(**kw))[0]


def test_no_contribution_is_unchanged():
    b = _quote()
    assert b.co2_offset == 0.0
    assert b.grand_total == 2000.0


def test_contribution_is_added_to_grand_total_and_breakdown():
    base = _quote()
    b = _quote(co2_offset_amount=25.5)
    assert b.co2_offset == 25.5
    assert b.grand_total == pytest.approx(base.grand_total + 25.5)
    # the deposit is unaffected; the extra lands in the pending balance
    assert b.deposit == base.deposit
    assert b.pending_balance == pytest.approx(base.pending_balance + 25.5)


def test_amount_is_rounded_to_cents():
    assert _quote(co2_offset_amount=10.006).co2_offset == 10.01


def test_full_payment_collects_it_now():
    b = _quote(co2_offset_amount=40.0, payment_plan="full")
    assert b.grand_total == 2040.0
    assert b.due_now == 2040.0


def test_bounds_are_enforced_with_a_friendly_message():
    for bad in (0.5, svc.CO2_OFFSET_MAX + 1):
        with pytest.raises(svc.PricingError, match="carbon contribution"):
            _quote(co2_offset_amount=bad)
    # edges are allowed
    assert _quote(co2_offset_amount=svc.CO2_OFFSET_MIN).co2_offset == svc.CO2_OFFSET_MIN
    assert _quote(co2_offset_amount=svc.CO2_OFFSET_MAX).co2_offset == svc.CO2_OFFSET_MAX


def test_schema_rejects_negative_and_non_finite_values():
    for bad in (-1, float("nan"), float("inf")):
        with pytest.raises(ValidationError):
            _req(co2_offset_amount=bad)


def test_zero_or_missing_means_not_selected():
    assert _quote(co2_offset_amount=0).co2_offset == 0.0
    assert _quote(co2_offset_amount=None).co2_offset == 0.0


def test_custom_trip_bounds_are_enforced():
    custom_cfg = models.MOTTripConfig(
        id="cfg_custom", slug="t", title="T", currency="EUR", starting_price=1000.0,
        min_pax=1, max_pax=10, deposit_per_person=100.0,
        co2_min_amount=5.0, co2_max_amount=500.0,
        booking_lead_days=0, duration_flex_days=0,
        addons=[],
    )
    # Below custom min (5.0)
    with pytest.raises(svc.PricingError, match="carbon contribution must be between 5 and 500"):
        svc.compute_quote(None, custom_cfg, _req(co2_offset_amount=4.99))

    # Above custom max (500.0)
    with pytest.raises(svc.PricingError, match="carbon contribution must be between 5 and 500"):
        svc.compute_quote(None, custom_cfg, _req(co2_offset_amount=500.01))

    # Valid within custom range
    b = svc.compute_quote(None, custom_cfg, _req(co2_offset_amount=50.0))[0]
    assert b.co2_offset == 50.0


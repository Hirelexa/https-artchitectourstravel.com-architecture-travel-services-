"""Global Payments Open Banking ("Bank Transfer" → pay by bank) for MOT.

No database or network: the DB session is a MagicMock and the GP client is
monkeypatched. Run from the repo root:

    python -m pytest backend/we_travel_service/tests/test_mot_bank_payment.py
"""
import hashlib
import json
import os
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

# db_config refuses to import without credentials; these tests never connect.
os.environ.setdefault("DB_USER", "test")
os.environ.setdefault("DB_PASSWORD", "test")

from backend.we_travel_service.app import mot_service as svc  # noqa: E402
from backend.we_travel_service.app import models  # noqa: E402
from backend.we_travel_service.app.config import settings  # noqa: E402
from backend.we_travel_service.app.integrations import globalpay_openbanking as gp  # noqa: E402
from backend.we_travel_service.app.schemas import mot_schemas as S  # noqa: E402


def _booking(payment_status="pending_payment", due_now=500.0, currency="EUR"):
    b = models.MOTBooking(
        id="bk1", reference="MOT-ABC123", currency=currency,
        start_date=datetime.now(timezone.utc), end_date=datetime.now(timezone.utc),
        grand_total=2000.0, due_now=due_now, paid_amount=0.0, pending_balance=2000.0,
        status=models.MOTBookingStatus.RESERVED, payment_status=payment_status,
        payment_provider=svc.BANK_PROVIDER, stripe_payment_intent_id="TRN_1",
    )
    b.schedule = [
        models.MOTPaymentSchedule(id="s1", sort_order=0, name="Deposit", kind="deposit",
                                  amount=due_now, currency=currency, status=models.MOTScheduleStatus.DUE),
        models.MOTPaymentSchedule(id="s2", sort_order=1, name="Balance", kind="installment",
                                  due_date=date.today() + timedelta(days=60), amount=1500.0,
                                  currency=currency, status=models.MOTScheduleStatus.PENDING),
    ]
    return b


@pytest.fixture
def emails(monkeypatch):
    sent = []
    monkeypatch.setattr(svc, "send_mot_booking_emails", lambda db, b: sent.append(b.id))
    return sent


def _gp_returns(monkeypatch, txn):
    calls = []

    def fake(txn_id):
        calls.append(txn_id)
        return txn
    monkeypatch.setattr(gp.GlobalPayOpenBankingClient, "get_transaction", staticmethod(fake))
    return calls


def test_captured_payment_marks_deposit_paid_and_sends_email(monkeypatch, emails):
    _gp_returns(monkeypatch, {"id": "TRN_1", "status": "CAPTURED", "amount": "50000", "currency": "EUR"})
    b = _booking()
    resp = svc._sync_bank_payment(MagicMock(), b)
    assert resp.payment_status == "deposit_paid"
    assert b.status == models.MOTBookingStatus.PAID_DEPOSIT
    assert b.paid_amount == 500.0 and b.pending_balance == 1500.0
    assert b.schedule[0].status == models.MOTScheduleStatus.PAID
    assert b.schedule[1].status == models.MOTScheduleStatus.PENDING
    assert emails == ["bk1"]


def test_real_gp_captured_shape_with_blank_amount_is_paid(monkeypatch, emails):
    # Shape returned by the GP sandbox for a completed bank payment: amount is "".
    _gp_returns(monkeypatch, {"id": "TRN_1", "status": "CAPTURED", "amount": "", "currency": "EUR",
                              "reference": "MOT-ABC123-1a2b3c4d",
                              "payment_method": {"result": "SUCCESS", "message": "SUCCESS"}})
    b = _booking()
    assert svc._sync_bank_payment(MagicMock(), b).payment_status == "deposit_paid"
    assert emails == ["bk1"]


def test_currency_or_reference_mismatch_is_never_marked_paid(monkeypatch, emails):
    for txn in ({"id": "TRN_1", "status": "CAPTURED", "amount": "", "currency": "GBP"},
                {"id": "TRN_1", "status": "CAPTURED", "amount": "", "currency": "EUR", "reference": "MOT-OTHER-1"},
                {"id": "TRN_OTHER", "status": "CAPTURED", "amount": "", "currency": "EUR"}):
        _gp_returns(monkeypatch, txn)
        b = _booking()
        with pytest.raises(svc.PricingError):
            svc._sync_bank_payment(MagicMock(), b)
        assert b.payment_status == "pending_payment"
    assert emails == []


def test_already_paid_does_not_call_gateway(monkeypatch, emails):
    calls = _gp_returns(monkeypatch, {})
    resp = svc._sync_bank_payment(MagicMock(), _booking(payment_status="deposit_paid"))
    assert resp.payment_status == "deposit_paid"
    assert calls == [] and emails == []


def test_initiated_payment_stays_pending_without_email(monkeypatch, emails):
    _gp_returns(monkeypatch, {"status": "INITIATED", "payment_method": {"message": "PAYMENT_INITIATED"},
                              "amount": "50000", "currency": "EUR"})
    b = _booking()
    assert svc._sync_bank_payment(MagicMock(), b).payment_status == "pending_payment"
    assert b.status == models.MOTBookingStatus.RESERVED
    assert emails == []


def test_cancelled_at_bank_marks_failed(monkeypatch, emails):
    _gp_returns(monkeypatch, {"status": "INITIATED", "payment_method": {"message": "FAILURE_CANCELED"}})
    b = _booking()
    assert svc._sync_bank_payment(MagicMock(), b).payment_status == "failed"
    assert emails == []


def test_amount_mismatch_is_never_marked_paid(monkeypatch, emails):
    _gp_returns(monkeypatch, {"status": "CAPTURED", "amount": "100", "currency": "EUR"})
    b = _booking()
    with pytest.raises(svc.PricingError):
        svc._sync_bank_payment(MagicMock(), b)
    assert b.payment_status == "pending_payment" and emails == []


def test_webhook_with_bad_signature_is_rejected(monkeypatch):
    calls = _gp_returns(monkeypatch, {})
    db = MagicMock()
    assert svc.handle_bank_payment_webhook(db, b'{"id":"TRN_1","status":"CAPTURED"}', "deadbeef") is False
    assert calls == []
    db.query.assert_not_called()


def test_signature_matches_gp_scheme(monkeypatch):
    monkeypatch.setattr(settings, "BANK_PAY_APP_KEY", "k3y")
    body = b'{"id": "TRN_1", "status": "CAPTURED"}'
    minified = json.dumps(json.loads(body), separators=(",", ":"))
    good = hashlib.sha512((minified + "k3y").encode()).hexdigest()
    assert gp.GlobalPayOpenBankingClient.verify_signature(body, good)
    assert gp.GlobalPayOpenBankingClient.verify_signature(body, good.upper())
    assert not gp.GlobalPayOpenBankingClient.verify_signature(body, None)


@pytest.mark.parametrize("status,message,expected", [
    ("CAPTURED", "", "paid"),
    ("FUNDED", "", "paid"),
    ("PENDING", "SUCCESS", "paid"),
    ("INITIATED", "PAYMENT_INITIATED", "pending"),
    ("PENDING", "PROCESSING", "pending"),
    ("DECLINED", "", "failed"),
    ("INITIATED", "FAILURE_INSUFFICIENT_FUNDS", "failed"),
    ("INITIATED", "PAYMENT_NOT_COMPLETED", "failed"),
])
def test_normalize_status(status, message, expected):
    assert gp.normalize_status({"status": status, "payment_method": {"message": message}}) == expected


def test_remittance_text_matches_gp_rules():
    assert gp.remittance_text("MOT-4F2A9C") == "MOT 4F2A9C"      # hyphens rejected by GP
    assert gp.remittance_text("x") == "ARTCHITECTOURS"            # too short for GP
    assert len(gp.remittance_text("A" * 40)) == 18


def test_local_urls_are_upgraded_to_https_for_gp():
    assert gp.gp_https_url("http://localhost:8081/b?x=1") == "https://localhost:8081/b?x=1"
    assert gp.gp_https_url("https://artchitectours.com/b") == "https://artchitectours.com/b"


def test_usd_and_bad_return_urls_are_refused(monkeypatch):
    monkeypatch.setattr(gp.GlobalPayOpenBankingClient, "is_configured", classmethod(lambda cls: True))
    with pytest.raises(svc.PricingError, match="EUR"):
        svc._check_bank_payment_available("USD", "https://artchitectours.com/b")
    with pytest.raises(svc.PricingError):
        svc._check_bank_payment_available("EUR", "http://evil.example/b")
    with pytest.raises(svc.PricingError):
        svc._check_bank_payment_available("EUR", "javascript:alert(1)")
    svc._check_bank_payment_available("EUR", "http://localhost:8081/make-your-own-trip/x/book")


def test_checkout_schema_accepts_openbank():
    req = S.MOTCheckoutRequest(
        quote_id="q", buyer_name="Test Buyer", buyer_email="t@example.com",
        passengers=[{"first_name": "A", "last_name": "B"}],
        payment_method="openbank", bank_return_url="https://artchitectours.com/b",
    )
    assert req.payment_method == "openbank"


def test_dev_return_bridge_only_wraps_http_localhost(monkeypatch):
    import base64
    monkeypatch.setattr(settings, "BANK_PAY_DEV_RETURN_BRIDGE_URL", "https://x.trycloudflare.com/")
    monkeypatch.setattr(svc, "_bridge_alive", lambda url: True)
    target = "http://localhost:8081/make-your-own-trip/hello?bank_booking=abc"
    bridged = svc._bridge_return_url(target)
    assert bridged.startswith("https://x.trycloudflare.com/r/")
    token = bridged.rsplit("/", 1)[1]
    assert base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode() == target
    assert "?" not in bridged  # GP appends its own ?X-GP-Signature=…
    assert svc._bridge_return_url("https://artchitectours.com/make-your-own-trip/x") is None
    monkeypatch.setattr(settings, "BANK_PAY_DEV_RETURN_BRIDGE_URL", None)
    assert svc._bridge_return_url(target) is None


def test_dead_bridge_is_never_given_to_gp(monkeypatch):
    # A stopped quick tunnel's hostname stops resolving (DNS_PROBE_FINISHED_NXDOMAIN);
    # the backend must fall back to the new-tab flow instead of stranding the customer.
    monkeypatch.setattr(settings, "BANK_PAY_DEV_RETURN_BRIDGE_URL", "https://gone.trycloudflare.com")
    svc._bridge_health.clear()
    import httpx

    def boom(*a, **k):
        raise httpx.ConnectError("getaddrinfo failed")
    monkeypatch.setattr(httpx, "get", boom)
    assert svc._bridge_return_url("http://localhost:8081/make-your-own-trip/x?bank_booking=abc") is None


def test_bridge_url_is_read_from_file_when_env_blank(monkeypatch, tmp_path):
    f = tmp_path / ".bank_return_bridge_url"
    f.write_text("https://fresh.trycloudflare.com" + chr(10), encoding="utf-8")
    monkeypatch.setattr(settings, "BANK_PAY_DEV_RETURN_BRIDGE_URL", None)
    monkeypatch.setattr(svc, "_BRIDGE_URL_FILE", str(f))
    monkeypatch.setattr(svc, "_bridge_alive", lambda url: url == "https://fresh.trycloudflare.com")
    out = svc._bridge_return_url("http://localhost:8081/make-your-own-trip/x?bank_booking=abc")
    assert out and out.startswith("https://fresh.trycloudflare.com/r/")

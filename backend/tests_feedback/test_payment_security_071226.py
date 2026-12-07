"""Release readiness 07/12/2026 — the four P0 payment fixes.

1. /payments/stripe/create-intent, /stripe/create-checkout-session,
   /paypal/create-order and /paypal/capture take the booking and the amount
   from the request: staff only (customers pay through the public booking
   flow and payment links). Invoices: a customer only gets their own.
2. Payment links: capture only the PayPal order the link created, for the
   link's amount; /confirm only finalises the link's own Stripe intent after
   Stripe reports it succeeded for the link's amount.
3. Webhooks: Stripe events need a valid signature; PayPal events need a
   configured, verified webhook and only PAYMENT.CAPTURE.COMPLETED for the
   amount due marks a payment paid; repeated events do nothing twice.
   PayPal capture calls also check the captured amount.
4. Public bookings: add-on prices come from the trip, not from the browser.

In-memory SQLite; Stripe / PayPal / e-mail are stubbed."""
import hashlib
import hmac
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402
from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from backend.we_travel_service.app import crud, models, services  # noqa: E402
from backend.we_travel_service.app import payment_method_guard  # noqa: E402
from backend.we_travel_service.app.config import settings  # noqa: E402
from backend.we_travel_service.app.db_config import get_db  # noqa: E402
from backend.we_travel_service.app.integrations import paypal as paypal_mod  # noqa: E402
from backend.we_travel_service.app.integrations import stripe as stripe_mod  # noqa: E402
from backend.we_travel_service.app.middleware.auth import get_current_user  # noqa: E402
from backend.we_travel_service.app.routers.v1 import payment_links, payments, public_bookings  # noqa: E402

TABLES = [models.User.__table__, models.Booking.__table__, models.Payment.__table__,
          models.PaymentLink.__table__, models.Supplier.__table__, models.SupplierPayment.__table__]
CUSTOMER = SimpleNamespace(id="u-customer", role="customer", is_active=True, email="c@example.com")
OTHER = SimpleNamespace(id="u-other", role="customer", is_active=True, email="o@example.com")
STAFF = SimpleNamespace(id="u-staff", role="staff", is_active=True, email="s@example.com")


@pytest.fixture()
def Session(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool) \
        .execution_options(schema_translate_map={"we_travel": None, "trip": None})
    for t in TABLES:
        t.create(engine)
    S = sessionmaker(bind=engine)
    db = S()
    db.add(models.Booking(id="b1", customer_id="u-customer", total_price=1000.0, balance_due=1000.0,
                          status=models.BookingStatus.PENDING))
    db.commit()
    db.close()
    sent = []
    for name in ("send_booking_confirmation", "send_payment_receipt", "send_invoice"):
        monkeypatch.setattr(services.EmailService, name, staticmethod(lambda *a, _n=name, **k: sent.append(_n)))
    monkeypatch.setattr(services, "_promote_contact_to_customer", lambda *a, **k: None)
    monkeypatch.setattr(services, "enqueue_and_broadcast", lambda *a, **k: None)
    monkeypatch.setattr(payment_method_guard, "ensure_enabled", lambda *a, **k: None)
    S.sent = sent
    return S


def _client(Session, router, prefix, user=None):
    app = FastAPI()
    app.include_router(router, prefix=prefix)

    def _db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _db
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _payment(Session, **kw):
    db = Session()
    p = models.Payment(**{"booking_id": "b1", "amount": 1000.0, "currency": "EUR", "method": "paypal",
                          "status": "pending", **kw})
    db.add(p)
    db.commit()
    pid = p.id
    db.close()
    return pid


def _get(Session, model, oid):
    db = Session()
    try:
        return db.query(model).filter(model.id == oid).first()
    finally:
        db.close()


# ── 1. Staff-only payment requests, own invoices ────────────────────────────

REQUESTS = [
    ("/payments/paypal/create-order", {"booking_id": "b1", "amount": 0.01, "currency": "EUR"}, None),
    ("/payments/paypal/capture", {"order_id": "ORDER-1"}, None),
    ("/payments/stripe/create-intent", {"booking_id": "b1", "amount": 0.5, "currency": "eur"}, None),
    ("/payments/stripe/create-checkout-session", None, {"booking_id": "b1", "amount": 0.5}),
]


@pytest.mark.parametrize("path,body,params", REQUESTS)
def test_customers_cannot_request_or_capture_payments(Session, path, body, params):
    c = _client(Session, payments.router, "/payments", CUSTOMER)
    r = c.post(path, json=body, params=params)
    assert r.status_code == 403


def test_staff_request_needs_an_existing_booking_and_positive_amount(Session, monkeypatch):
    monkeypatch.setattr(services.PaymentService, "create_paypal_order",
                        staticmethod(lambda db, b, a, c: {"order_id": "ORDER-9", "status": "CREATED"}))
    c = _client(Session, payments.router, "/payments", STAFF)
    assert c.post("/payments/paypal/create-order", json={"booking_id": "b1", "amount": 250, "currency": "EUR"}).status_code == 200
    assert c.post("/payments/paypal/create-order", json={"booking_id": "nope", "amount": 250, "currency": "EUR"}).status_code == 404
    assert c.post("/payments/paypal/create-order", json={"booking_id": "b1", "amount": 0, "currency": "EUR"}).status_code in (400, 422)


def test_invoice_only_for_the_booking_owner_or_staff(Session, monkeypatch):
    monkeypatch.setattr(services.PDFService, "generate_invoice_pdf", staticmethod(lambda db, bid: b"%PDF-1.4"))
    assert _client(Session, payments.router, "/payments", OTHER).get("/payments/invoices/b1/pdf").status_code == 404
    assert _client(Session, payments.router, "/payments", CUSTOMER).get("/payments/invoices/b1/pdf").status_code == 200
    assert _client(Session, payments.router, "/payments", STAFF).get("/payments/invoices/b1/pdf").status_code == 200


# ── 2. Payment links ────────────────────────────────────────────────────────

def _link(Session, **kw):
    db = Session()
    link = models.PaymentLink(**{"token": "tok", "client_name": "Ann", "client_email": "a@example.com",
                                 "amount": 300.0, "currency": "EUR", "status": "pending",
                                 "expires_at": datetime.now(timezone.utc) + timedelta(days=3), **kw})
    db.add(link)
    db.commit()
    db.close()


@pytest.fixture()
def marked(monkeypatch):
    calls = []

    def _mark(db, link, payment_method, provider_ref, raw_metadata=None):
        link.status = "paid"
        db.commit()
        calls.append((payment_method, provider_ref))
        return link
    monkeypatch.setattr(crud.PaymentLinkCRUD, "mark_paid", staticmethod(_mark))
    return calls


def test_link_capture_only_its_own_paypal_order_for_its_amount(Session, monkeypatch, marked):
    _link(Session, paypal_order_id="ORDER-LINK")
    c = _client(Session, payment_links.public_router, "/public/payment-links")
    seen = []

    def capture(order_id):
        seen.append(order_id)
        return {"order_id": order_id, "status": "COMPLETED", "capture_id": "CAP", "amount": 300.0, "currency": "EUR"}
    monkeypatch.setattr(paypal_mod.PayPalClient, "capture_order", classmethod(lambda cls, oid: capture(oid)))

    r = c.post("/public/payment-links/tok/capture-paypal-order", json={"order_id": "ORDER-CHEAP"})
    assert r.status_code == 400 and seen == [] and marked == []
    r = c.post("/public/payment-links/tok/capture-paypal-order", json={})
    assert r.status_code == 200 and seen == ["ORDER-LINK"] and marked == [("paypal", "ORDER-LINK")]


def test_link_capture_refuses_a_smaller_captured_amount(Session, monkeypatch, marked):
    _link(Session, paypal_order_id="ORDER-LINK")
    monkeypatch.setattr(paypal_mod.PayPalClient, "capture_order", classmethod(
        lambda cls, oid: {"order_id": oid, "status": "COMPLETED", "capture_id": "C", "amount": 1.0, "currency": "EUR"}))
    r = _client(Session, payment_links.public_router, "/public/payment-links").post(
        "/public/payment-links/tok/capture-paypal-order", json={"order_id": "ORDER-LINK"})
    assert r.status_code == 400 and marked == []


def _intent(status="succeeded", amount=30000, currency="eur"):
    return {"payment_intent_id": "pi_link", "status": status, "amount": amount, "amount_received": amount, "currency": currency}


@pytest.mark.parametrize("body,code", [
    ({"payment_method": "paypal", "provider_ref": "ANY"}, 400),
    ({"payment_method": "bank", "provider_ref": "REF"}, 400),
    ({"payment_method": "stripe", "provider_ref": "pi_other"}, 400),
])
def test_link_confirm_never_trusts_the_browser(Session, monkeypatch, marked, body, code):
    _link(Session, stripe_payment_intent_id="pi_link")
    monkeypatch.setattr(stripe_mod.StripeClient, "retrieve_payment_intent", staticmethod(lambda ref: _intent()))
    r = _client(Session, payment_links.public_router, "/public/payment-links").post("/public/payment-links/tok/confirm", json=body)
    assert r.status_code == code and marked == []


@pytest.mark.parametrize("intent,code,paid", [
    (_intent(status="requires_payment_method"), 400, False),
    (_intent(amount=100), 400, False),
    (_intent(currency="usd"), 400, False),
    (_intent(status="processing"), 200, False),
    (_intent(), 200, True),
])
def test_link_confirm_checks_the_stripe_intent(Session, monkeypatch, marked, intent, code, paid):
    _link(Session, stripe_payment_intent_id="pi_link")
    monkeypatch.setattr(stripe_mod.StripeClient, "retrieve_payment_intent", staticmethod(lambda ref: intent))
    r = _client(Session, payment_links.public_router, "/public/payment-links").post(
        "/public/payment-links/tok/confirm", json={"payment_method": "card", "provider_ref": "pi_link"})
    assert r.status_code == code and bool(marked) is paid


def test_link_confirm_unverifiable_is_not_paid(Session, monkeypatch, marked):
    _link(Session, stripe_payment_intent_id="pi_link")

    def boom(ref):
        raise RuntimeError("stripe down")
    monkeypatch.setattr(stripe_mod.StripeClient, "retrieve_payment_intent", staticmethod(boom))
    r = _client(Session, payment_links.public_router, "/public/payment-links").post(
        "/public/payment-links/tok/confirm", json={"payment_method": "stripe", "provider_ref": "pi_link"})
    assert r.status_code == 502 and marked == []


# ── 3. Webhooks and captures ────────────────────────────────────────────────

def test_stripe_event_needs_a_configured_secret_and_valid_signature(monkeypatch):
    payload = json.dumps({"id": "evt_1", "type": "payment_intent.succeeded", "data": {"object": {}}}).encode()
    monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", "")
    with pytest.raises(ValueError):
        stripe_mod.StripeClient.construct_webhook_event(payload, "t=1,v1=abc")
    monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", "whsec_test")
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "sk_test_x")
    with pytest.raises(ValueError):
        stripe_mod.StripeClient.construct_webhook_event(payload, "")
    with pytest.raises(ValueError):
        stripe_mod.StripeClient.construct_webhook_event(payload, "t=1,v1=deadbeef")
    ts = int(time.time())
    sig = hmac.new(b"whsec_test", f"{ts}.{payload.decode()}".encode(), hashlib.sha256).hexdigest()
    event = stripe_mod.StripeClient.construct_webhook_event(payload, f"t={ts},v1={sig}")
    assert stripe_mod._val(event, "id") == "evt_1"


def test_unsigned_stripe_webhook_is_refused(Session, monkeypatch):
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "sk_test_x")
    monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", "whsec_test")
    pid = _payment(Session, method="card", stripe_payment_intent_id="pi_1", provider_ref="pi_1")
    body = json.dumps({"type": "payment_intent.succeeded",
                       "data": {"object": {"id": "pi_1", "amount_received": 100000, "currency": "eur", "metadata": {"booking_id": "b1"}}}})
    r = _client(Session, payments.router, "/payments").post("/payments/stripe/webhook", content=body,
                                                             headers={"stripe-signature": "t=1,v1=forged"})
    assert r.status_code == 400
    assert _get(Session, models.Payment, pid).status == "pending"


def _stripe_event(Session, monkeypatch, obj):
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "sk_test_x")
    monkeypatch.setattr(stripe_mod.StripeClient, "construct_webhook_event",
                        staticmethod(lambda payload, sig: {"type": "payment_intent.succeeded", "data": {"object": obj}}))
    db = Session()
    try:
        return services.PaymentService.handle_stripe_webhook(db, b"{}", "sig")
    finally:
        db.close()


def test_stripe_success_for_the_amount_due_once(Session, monkeypatch):
    pid = _payment(Session, method="card", stripe_payment_intent_id="pi_1", provider_ref="pi_1")
    obj = {"id": "pi_1", "amount_received": 100000, "currency": "eur", "metadata": {"booking_id": "b1"}}
    _stripe_event(Session, monkeypatch, obj)
    assert _get(Session, models.Payment, pid).status == "completed"
    assert getattr(_get(Session, models.Booking, "b1").status, "value", None) == "confirmed"
    first = list(Session.sent)
    _stripe_event(Session, monkeypatch, obj)  # same event delivered again
    assert Session.sent == first and "send_booking_confirmation" in first


def test_stripe_success_with_a_smaller_amount_is_not_paid(Session, monkeypatch):
    pid = _payment(Session, method="card", stripe_payment_intent_id="pi_1", provider_ref="pi_1")
    _stripe_event(Session, monkeypatch, {"id": "pi_1", "amount_received": 1, "currency": "eur", "metadata": {"booking_id": "b1"}})
    assert _get(Session, models.Payment, pid).status == "pending"
    assert getattr(_get(Session, models.Booking, "b1").status, "value", None) == "pending"


def test_stripe_booking_fallback_only_matches_one_pending_card_payment(Session, monkeypatch):
    bank = _payment(Session, method="bank_transfer", amount=1000.0)
    other_amount = _payment(Session, method="card", amount=200.0)
    card = _payment(Session, method="card", amount=1000.0)
    _stripe_event(Session, monkeypatch, {"id": "pi_new", "amount_received": 100000, "currency": "eur", "metadata": {"booking_id": "b1"}})
    assert _get(Session, models.Payment, card).status == "completed"
    assert _get(Session, models.Payment, bank).status == "pending"
    assert _get(Session, models.Payment, other_amount).status == "pending"


def _paypal_event(event_type, amount="1000.00", order_id="ORDER-1"):
    return {"event_type": event_type, "resource": {
        "id": "CAPTURE-1" if event_type == "PAYMENT.CAPTURE.COMPLETED" else order_id,
        "amount": {"value": amount, "currency_code": "EUR"},
        "supplementary_data": {"related_ids": {"order_id": order_id}},
    }}


def _paypal_handle(Session, payload):
    db = Session()
    try:
        return services.PayPalWebhookService.handle(db, payload, headers={}, raw_body=b"{}")
    finally:
        db.close()


def test_paypal_webhook_refused_without_configured_verification(Session, monkeypatch):
    pid = _payment(Session, provider_ref="ORDER-1")
    monkeypatch.setattr(settings, "PAYPAL_WEBHOOK_ID", "")
    with pytest.raises(HTTPException) as e:
        _paypal_handle(Session, _paypal_event("PAYMENT.CAPTURE.COMPLETED"))
    assert e.value.status_code == 400
    monkeypatch.setattr(settings, "PAYPAL_WEBHOOK_ID", "WH-1")
    monkeypatch.setattr(paypal_mod.PayPalClient, "verify_webhook_signature", classmethod(lambda cls, h, b, w: False))
    with pytest.raises(HTTPException):
        _paypal_handle(Session, _paypal_event("PAYMENT.CAPTURE.COMPLETED"))
    assert _get(Session, models.Payment, pid).status == "pending"


@pytest.mark.parametrize("event_type,amount,expected", [
    ("CHECKOUT.ORDER.APPROVED", "1000.00", "pending"),      # approved is not paid
    ("PAYMENT.CAPTURE.COMPLETED", "0.01", "pending"),        # too little
    ("PAYMENT.CAPTURE.COMPLETED", "1000.00", "completed"),
])
def test_paypal_webhook_only_completed_capture_for_the_amount_due(Session, monkeypatch, event_type, amount, expected):
    pid = _payment(Session, provider_ref="ORDER-1")
    monkeypatch.setattr(settings, "PAYPAL_WEBHOOK_ID", "WH-1")
    monkeypatch.setattr(paypal_mod.PayPalClient, "verify_webhook_signature", classmethod(lambda cls, h, b, w: True))
    _paypal_handle(Session, _paypal_event(event_type, amount))
    assert _get(Session, models.Payment, pid).status == expected


@pytest.mark.parametrize("amount,code,expected", [(0.01, 400, "pending"), (1000.0, None, "completed")])
def test_paypal_capture_checks_the_captured_amount(Session, monkeypatch, amount, code, expected):
    pid = _payment(Session, provider_ref="ORDER-1")
    monkeypatch.setattr(settings, "PAYPAL_CLIENT_ID", "client")
    monkeypatch.setattr(paypal_mod.PayPalClient, "capture_order", classmethod(
        lambda cls, oid: {"order_id": oid, "status": "COMPLETED", "capture_id": "CAP-1", "amount": amount, "currency": "EUR"}))
    db = Session()
    try:
        if code:
            with pytest.raises(HTTPException) as e:
                services.PaymentService.capture_paypal_order(db, "ORDER-1")
            assert e.value.status_code == code
        else:
            services.PaymentService.capture_paypal_order(db, "ORDER-1")
    finally:
        db.close()
    assert _get(Session, models.Payment, pid).status == expected


def test_paypal_order_summary_reads_the_captured_amount():
    data = {"id": "O", "status": "COMPLETED", "purchase_units": [{"payments": {"captures": [
        {"id": "C", "amount": {"value": "250.50", "currency_code": "eur"}}]}}]}
    assert paypal_mod._order_summary(data) == {"order_id": "O", "status": "COMPLETED", "capture_id": "C",
                                               "amount": 250.5, "currency": "EUR"}
    assert paypal_mod._order_summary({"id": "O", "status": "CREATED"})["amount"] is None


def test_amount_matches():
    assert services.amount_matches(300.0, 300.0, "eur", "EUR")
    assert services.amount_matches(300.004, 300.0)
    assert not services.amount_matches(299.0, 300.0)
    assert not services.amount_matches(None, 300.0)
    assert not services.amount_matches(300.0, 300.0, "usd", "EUR")


# ── 4. Add-on prices from the trip ──────────────────────────────────────────

META = {"addons": [
    {"id": "a1", "name": "Single room", "price": 1100, "limit": 2},
    {"name": "Museum pass", "price": 40},
    {"name": "Hidden", "price": 5, "enabled": False},
]}


def _addons(*items):
    return [public_bookings.PublicAddon(**i) for i in items]


def test_addon_price_comes_from_the_trip_not_the_browser():
    lines = public_bookings._price_addons(META, _addons(
        {"name": " single  ROOM ", "quantity": 1, "price": 1},
        {"name": "Museum pass", "quantity": 2, "price": -500},
        {"name": "Museum pass", "quantity": 1, "price": 0},
        {"name": "Museum pass", "quantity": 0, "price": 0},
    ))
    assert lines == [("Single room", 1, 1100.0), ("Museum pass", 3, 40.0)]
    assert public_bookings._price_addons(META, _addons({"name": "x", "id": "a1", "quantity": 2})) == [("Single room", 2, 1100.0)]
    assert public_bookings._price_addons(META, None) == []


@pytest.mark.parametrize("item", [
    {"name": "Free helicopter", "quantity": 1, "price": 0},
    {"name": "Hidden", "quantity": 1, "price": 5},
    {"name": "Museum pass", "quantity": -3, "price": 40},
    {"name": "Single room", "quantity": 3, "price": 1100},
    {"name": "Museum pass", "quantity": 101, "price": 40},
])
def test_addon_refused(item):
    with pytest.raises(HTTPException) as e:
        public_bookings._price_addons(META, _addons(item))
    assert e.value.status_code == 422

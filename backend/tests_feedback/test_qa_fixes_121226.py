"""QA list 12/12/2026 — backend side.

#1 email links: one env-driven public base URL (public_urls), never a silent
   localhost outside development; the MOT voucher's "View Full Trip Itinerary"
   opens the booking's private /my-trip/<signed token> page, served by
   GET /public/my-trip/{token}.
#2 tours image upload: type / size refused with a readable message.
#3 insurance clauses PDF: Site settings → Booking defaults → public MOT trip.
#4 booking window: one rule (Europe/Madrid day) for the API and the payloads;
   no deposit once the balance would already be due.
#5 map regions: language-independent regionCode.
#7 /public/settings/site-urls for the Admin's trip URL prefix.

SQLite in memory, from the repo root:
    python -m pytest backend/tests_feedback/test_qa_fixes_121226.py -q
"""
import json
import logging
import os
import sys
from datetime import date, datetime, timedelta, timezone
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

from backend.we_travel_service.app import booking_window as bw  # noqa: E402
from backend.we_travel_service.app import crud, models, mot_service, public_urls  # noqa: E402
from backend.we_travel_service.app import site_settings as ss  # noqa: E402
from backend.we_travel_service.app.config import settings  # noqa: E402
from backend.we_travel_service.app.db_config import get_db  # noqa: E402
from backend.we_travel_service.app.next_departures import company_today  # noqa: E402
from backend.we_travel_service.app.routers.v1 import my_trip as my_trip_router  # noqa: E402
from backend.we_travel_service.app.routers.v1 import public_bookings, public_settings  # noqa: E402

SITE = "https://trips.example.com"


@pytest.fixture()
def prod(monkeypatch):
    """Production-like environment with the public URLs configured."""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(settings, "TRIPS_SITE_URL", SITE)
    monkeypatch.setattr(settings, "APP_URL", "https://api.example.com")
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", None)
    monkeypatch.setattr(settings, "SECRET_KEY", "test-secret")
    public_urls._reported.clear()


# ── #1 public URLs ───────────────────────────────────────────────────────────
def test_site_url_uses_the_configured_public_url(prod):
    assert public_urls.site_url("/trips/x") == f"{SITE}/trips/x"
    assert public_urls.site_url() == SITE
    assert public_urls.api_url("/we-travel/api/v1/x") == "https://api.example.com/we-travel/api/v1/x"


@pytest.mark.parametrize("value", ["", "http://localhost:8080", "http://127.0.0.1:8080/", "trips.example.com", "/trips"])
def test_no_silent_localhost_outside_development(prod, monkeypatch, caplog, value):
    monkeypatch.setattr(settings, "TRIPS_SITE_URL", value)
    with caplog.at_level(logging.ERROR):
        assert public_urls.site_url("/trips/x") is None
    assert "TRIPS_SITE_URL" in caplog.text
    assert public_urls.check_public_urls() == ["TRIPS_SITE_URL"]


def test_unset_app_env_counts_as_production(prod, monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setattr(settings, "TRIPS_SITE_URL", "")
    assert public_urls.site_url("/x") is None


@pytest.mark.parametrize("env", ["development", "dev", "local", "test"])
def test_development_keeps_the_local_defaults(prod, monkeypatch, env):
    monkeypatch.setenv("APP_ENV", env)
    monkeypatch.setattr(settings, "TRIPS_SITE_URL", "")
    monkeypatch.setattr(settings, "APP_URL", "")
    assert public_urls.site_url("/trips/x") == "http://localhost:8080/trips/x"
    assert public_urls.api_url("/a") == "http://localhost:8000/a"
    assert public_urls.check_public_urls() == []


def test_api_url_prefers_public_base_url(prod, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "https://cdn-api.example.com/")
    assert public_urls.api_url("/x") == "https://cdn-api.example.com/x"


def test_itinerary_token_round_trip_and_tampering(prod):
    token = public_urls.itinerary_token("mot", "abc-123")
    assert public_urls.parse_itinerary_token(token) == ("mot", "abc-123")
    kind, bid, sig = token.split(".")
    assert public_urls.parse_itinerary_token(f"{kind}.abc-124.{sig}") is None
    assert public_urls.parse_itinerary_token(f"{kind}.{bid}.{sig[:-1]}x") is None
    assert public_urls.parse_itinerary_token("abc-123") is None
    assert public_urls.itinerary_url("mot", "abc-123") == f"{SITE}/my-trip/{token}"


def _mot_booking(**over):
    cfg = SimpleNamespace(id="cfg1", title="Lyon, La Tourette & Basel", destination="Lyon", slug="lyon-and-basel",
                          min_days=5, hero_image=None, itinerary=[], translations=[])
    values = dict(id="mot-1", reference="MOT-ABC123", config=cfg, config_id="cfg1", customer_email="a@example.com",
                  customer_name="Ana Test", start_date=datetime(2027, 4, 7), end_date=datetime(2027, 4, 11),
                  num_pax=2, passenger_details_json="[]", selected_hotels_json="[]", selected_addons_json="[]",
                  selected_flights_json=None, schedule=[], grand_total=3492.17, paid_amount=885.17,
                  pending_balance=2607.0, currency="EUR", source_language="en", status=models.MOTBookingStatus.PAID_DEPOSIT,
                  paid_amount_ok=True, payment_status="deposit_paid", stripe_payment_intent_id=None,
                  payment_provider="paypal")
    values.update(over)
    return SimpleNamespace(**values)


def test_voucher_button_opens_the_bookings_itinerary_page(prod, monkeypatch):
    from backend.we_travel_service.app import services

    monkeypatch.setattr(services.EmailService, "send_booking_confirmation", staticmethod(lambda *a, **k: True))
    monkeypatch.setattr(services.EmailService, "send_payment_receipt", staticmethod(lambda *a, **k: True))
    sent = []
    monkeypatch.setattr(mot_service, "_send_registry_email", lambda db, key, b, v, subj, html: sent.append((key, v, html)))
    mot_service.send_mot_booking_emails(None, _mot_booking())
    key, variables, html = sent[0]
    assert key == "mot_trip_voucher"
    url = public_urls.itinerary_url("mot", "mot-1")
    assert url.startswith(f"{SITE}/my-trip/")
    assert variables["trip_url"] == url
    assert "View Full Trip Itinerary" in html and url in html
    assert "localhost" not in html


def test_voucher_without_a_configured_site_has_no_dead_button(prod, monkeypatch):
    from backend.we_travel_service.app import services

    monkeypatch.setattr(settings, "TRIPS_SITE_URL", "")
    monkeypatch.setattr(services.EmailService, "send_booking_confirmation", staticmethod(lambda *a, **k: True))
    monkeypatch.setattr(services.EmailService, "send_payment_receipt", staticmethod(lambda *a, **k: True))
    sent = []
    monkeypatch.setattr(mot_service, "_send_registry_email", lambda db, key, b, v, subj, html: sent.append((key, v, html)))
    mot_service.send_mot_booking_emails(None, _mot_booking())
    _key, variables, html = sent[0]
    assert variables["trip_url"] == ""
    assert "View Full Trip Itinerary" not in html
    assert "localhost" not in html


# ── #1 the itinerary page data ───────────────────────────────────────────────
MOT_TABLES = [models.MOTTripConfig, models.MOTTripTranslation, models.MOTItineraryDay, models.MOTHighlight,
              models.MOTTripAddon, models.MOTBooking, models.MOTBookingPassenger, models.MOTBookingAddon,
              models.MOTPaymentSchedule]


@pytest.fixture()
def mot_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool) \
        .execution_options(schema_translate_map={"we_travel": None})
    models.Base.metadata.create_all(engine, tables=[m.__table__ for m in MOT_TABLES])
    db = sessionmaker(bind=engine)()
    cfg = models.MOTTripConfig(id="cfg1", slug="lyon-and-basel", title="Lyon, La Tourette & Basel",
                               destination="Lyon", status=models.MOTTripStatus.PUBLISHED)
    db.add(cfg)
    for n, title in ((1, "Arrival in Lyon"), (2, "La Tourette"), (3, "Basel")):
        db.add(models.MOTItineraryDay(id=f"d{n}", config_id="cfg1", day_number=n, title=title, body=f"Day {n} body"))
    booking = models.MOTBooking(
        id="mot-1", reference="MOT-ABC123", config_id="cfg1", customer_name="Ana Test", customer_email="a@example.com",
        start_date=datetime(2027, 4, 7, tzinfo=timezone.utc), end_date=datetime(2027, 4, 9, tzinfo=timezone.utc),
        num_pax=2, grand_total=3492.17, paid_amount=885.17, pending_balance=2607.0, due_now=885.17,
        selected_hotels_json=json.dumps([{"city": "Lyon", "name": "Hôtel Le Royal", "nights": 2, "stars": 4},
                                         {"city": "Basel", "name": None, "nights": 1}]),
        status=models.MOTBookingStatus.PAID_DEPOSIT,
    )
    db.add(booking)
    db.add(models.MOTBookingAddon(mot_booking_id="mot-1", title="Custom Excursion", quantity=1))
    db.add(models.MOTPaymentSchedule(mot_booking_id="mot-1", sort_order=1, name="Final balance", kind="final",
                                     due_date=date(2027, 3, 8), amount=2607.0))
    db.commit()
    yield db
    db.close()


@pytest.fixture()
def my_trip_client(mot_db):
    app = FastAPI()
    app.include_router(my_trip_router.router, prefix="/public/my-trip")
    app.dependency_overrides[get_db] = lambda: mot_db
    return TestClient(app)


def test_itinerary_page_payload(prod, my_trip_client):
    token = public_urls.itinerary_token("mot", "mot-1")
    res = my_trip_client.get(f"/public/my-trip/{token}")
    assert res.status_code == 200
    assert "no-store" in res.headers["cache-control"]
    body = res.json()
    assert body["reference"] == "MOT-ABC123"
    assert body["tripTitle"] == "Lyon, La Tourette & Basel"
    assert [(d["day"], d["date"], d["title"]) for d in body["days"]] == [
        (1, "2027-04-07", "Arrival in Lyon"), (2, "2027-04-08", "La Tourette"), (3, "2027-04-09", "Basel")]
    assert body["hotels"][0] == {**body["hotels"][0], "city": "Lyon", "checkIn": "2027-04-07", "checkOut": "2027-04-09"}
    assert body["hotels"][1]["ownHotel"] is True and body["hotels"][1]["checkIn"] == "2027-04-09"
    assert body["addons"] == [{"name": "Custom Excursion", "quantity": 1}]
    assert body["payments"]["balance"] == 2607.0
    assert body["payments"]["schedule"][0]["dueDate"] == "2027-03-08"
    assert body["tripUrl"] == f"{SITE}/make-your-own-trip/lyon-and-basel"


def test_itinerary_page_refuses_bad_or_cancelled_links(prod, my_trip_client, mot_db):
    token = public_urls.itinerary_token("mot", "mot-1")
    assert my_trip_client.get(f"/public/my-trip/{token[:-2]}xx").status_code == 404
    assert my_trip_client.get("/public/my-trip/mot-1").status_code == 404
    mot_db.query(models.MOTBooking).filter_by(id="mot-1").update({"status": models.MOTBookingStatus.CANCELLED})
    mot_db.commit()
    assert my_trip_client.get(f"/public/my-trip/{token}").status_code == 404


# ── #4 booking window ────────────────────────────────────────────────────────
def test_closes_on_and_boundaries():
    dep = date(2027, 1, 21)
    assert bw.closes_on(dep, 90) == date(2026, 10, 23)  # the date the client saw
    assert bw.is_closed(dep, 90, today=date(2026, 10, 23)) is False  # last day still open
    assert bw.is_closed(dep, 90, today=date(2026, 10, 24)) is True
    assert bw.is_closed("2027-01-21T10:00:00Z", "90", today=date(2026, 12, 12)) is True
    # No lead time: open until the departure day itself, never after it.
    assert bw.closes_on(dep, 0) == dep
    assert bw.is_closed(dep, 0, today=date(2027, 1, 21)) is False
    assert bw.is_closed(dep, 0, today=date(2027, 1, 22)) is True
    assert bw.closes_on(None, 90) is None and bw.is_closed(None, 90) is False


def test_today_is_the_madrid_day_not_utc():
    # 23:30 UTC on 23/10 is already 24/10 in Madrid (UTC+2 in October).
    late = datetime(2026, 10, 23, 23, 30, tzinfo=timezone.utc)
    assert company_today(late) == date(2026, 10, 24)
    assert bw.is_closed(date(2027, 1, 21), 90, today=company_today(late)) is True


def test_deposit_only_while_the_balance_is_not_yet_due():
    dep = date(2027, 1, 21)
    assert bw.balance_due_on(dep, 30) == date(2026, 12, 22)
    assert bw.deposit_allowed(dep, 30, today=date(2026, 12, 21)) is True
    assert bw.deposit_allowed(dep, 30, today=date(2026, 12, 22)) is False
    assert bw.deposit_allowed(None, 30) is True


@pytest.fixture()
def booking_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool) \
        .execution_options(schema_translate_map={"we_travel": None, "trip": None})
    # The public detail reads many related tables: create every one SQLite can
    # render (a few Postgres-only JSONB tables registered by other modules are skipped).
    for table in models.Base.metadata.sorted_tables:
        try:
            table.create(engine)
        except Exception:  # noqa: BLE001
            pass
    db = sessionmaker(bind=engine)()
    yield db
    db.close()


def _open_trip(db, departure: date, lead_days=90):
    trip = models.Trip(id="t-brazil", title="Architectural Trip to Brazil", slug="architectural-trip-to-brazil",
                       status=models.TripStatus.ACTIVE,
                       trip_metadata=json.dumps({"bookingPolicy": {"leadDays": lead_days},
                                                 "packages": [{"id": "p1", "name": "Standard", "price": 4590}]}))
    db.add(trip)
    db.add(models.Tour(id="tour-1", trip_id="t-brazil", departure_date=datetime.combine(departure, datetime.min.time()),
                       available_slots=9, booked_slots=0, status="scheduled"))
    db.commit()
    return trip


def test_closed_departure_is_refused_with_its_closing_date(booking_db, monkeypatch):
    from backend.we_travel_service.app import next_departures

    monkeypatch.setattr(next_departures, "company_today", lambda now=None: date(2026, 12, 12))
    _open_trip(booking_db, date(2027, 1, 21))
    app = FastAPI()
    app.include_router(public_bookings.router, prefix="/public/bookings")
    app.dependency_overrides[get_db] = lambda: booking_db
    res = TestClient(app).post("/public/bookings", json={
        "tripSlug": "architectural-trip-to-brazil", "name": "Ana Test", "email": "ana@example.com", "phone": "+34 600",
        "travelers": 1, "paymentMethod": "other", "tourId": "tour-1", "departureDate": "2027-01-21",
        "paymentAmountType": "deposit"})
    assert res.status_code == 400
    assert "closed on 23/10/2026 (90 days before departure)" in res.json()["detail"]


def test_list_payload_carries_closing_dates_and_region(booking_db):
    _open_trip(booking_db, date(2027, 1, 21))
    trip = booking_db.query(models.Trip).first()
    item = crud.trip_to_public_list_item(trip, [], booking_db)
    assert item["bookingLeadDays"] == 90
    assert item["departures"][0]["bookingClosesOn"] == "2026-10-23"
    assert item["regionCode"] == "other"  # no destination record
    detail = crud.trip_to_public_detail(trip, [], booking_db)
    assert detail["balanceDueDays"] == 30
    # The deposit the booking endpoint charges for packages without their own.
    assert detail["defaultDepositPerTraveler"] == public_bookings._FALLBACK_DEPOSIT_PER_TRAVELER == 500.0
    assert detail["departures"][0]["bookingClosesOn"] == "2026-10-23"


# ── #5 regions ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("continent,code", [
    ("European Architecture", "europe"), ("Mediterranean-European Architecture", "europe"),
    ("America", "americas"), ("South America", "americas"), ("Asia and Oceania", "asia-me"),
    ("Africa and Middle East", "asia-me"), ("", "other"), (None, "other"),
])
def test_region_code_from_the_stored_english_region(continent, code):
    assert crud.region_code(continent) == code


# ── #3 insurance clauses PDF ─────────────────────────────────────────────────
@pytest.mark.parametrize("raw,clean", [
    ("https://res.cloudinary.com/x/insurance.pdf", "https://res.cloudinary.com/x/insurance.pdf"),
    ("/uploads/insurance.pdf", "/uploads/insurance.pdf"),
    ("javascript:alert(1)", ""), ("//evil.example/x.pdf", ""), (None, ""),
])
def test_insurance_clauses_url_is_validated(raw, clean):
    assert ss.normalize_booking({"insuranceClausesUrl": raw})["insuranceClausesUrl"] == clean


def test_insurance_clauses_url_reaches_the_public_mot_trip(monkeypatch, mot_db):
    from backend.we_travel_service.app.routers import mot as mot_router

    monkeypatch.setattr(ss, "booking_defaults", lambda db=None: {"insuranceClausesUrl": "https://x.example/ins.pdf"})
    app = FastAPI()
    app.include_router(mot_router.router)
    app.dependency_overrides[get_db] = lambda: mot_db
    res = TestClient(app).get("/api/v1/mot/public/trips/lyon-and-basel")
    assert res.status_code == 200
    assert res.json()["insurance_clauses_url"] == "https://x.example/ins.pdf"
    monkeypatch.setattr(ss, "booking_defaults", lambda db=None: {})
    assert TestClient(app).get("/api/v1/mot/public/trips/lyon-and-basel").json()["insurance_clauses_url"] is None


# ── #2 tours image upload ────────────────────────────────────────────────────
def test_tours_upload_refuses_with_a_readable_reason(monkeypatch):
    from backend.tours_service.app import app as tours_app

    monkeypatch.setattr(settings, "MAX_IMAGE_UPLOAD_MB", 1)
    check = tours_app._checked_image_upload
    with pytest.raises(HTTPException) as exc:
        check("big.jpg", "image/jpeg", b"\xff" * (2 * 1024 * 1024), False)
    assert exc.value.status_code == 413
    assert exc.value.detail == "File too large (2.0 MB). Images can be at most 1 MB."
    with pytest.raises(HTTPException) as exc:
        check("notes.pdf", "application/pdf", b"%PDF", False)
    assert exc.value.status_code == 415 and "Unsupported format (.pdf)" in exc.value.detail
    with pytest.raises(HTTPException) as exc:
        check("empty.png", "image/png", b"", False)
    assert exc.value.status_code == 400
    content, name = check("ok.gif", "image/gif", b"GIF89a....", False)
    assert name == "ok.gif" and content.startswith(b"GIF89a")


# ── #7 site URLs for the Admin ───────────────────────────────────────────────
def test_site_urls_endpoint(prod, monkeypatch):
    monkeypatch.setenv("TOURS_SITE_URL", "https://tours.example.com/")
    app = FastAPI()
    app.include_router(public_settings.router, prefix="/public/settings")
    assert TestClient(app).get("/public/settings/site-urls").json() == {
        "tripsSiteUrl": SITE, "toursSiteUrl": "https://tours.example.com"}
    monkeypatch.setattr(settings, "TRIPS_SITE_URL", "http://localhost:8080")
    assert TestClient(app).get("/public/settings/site-urls").json()["tripsSiteUrl"] is None

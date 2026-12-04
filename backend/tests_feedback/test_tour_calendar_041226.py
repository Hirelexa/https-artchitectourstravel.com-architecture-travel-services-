"""Client feedback 04/12 — "Book Now": open or close specific dates of a tour
from the admin calendar (trip_metadata.open_dates / closed_dates), served fresh
to the booking modal and enforced by the public booking endpoint.

Runs on a SQLite database (the we_travel schema mapped away), from the repo root:
    python -m pytest backend/tests_feedback/test_tour_calendar_041226.py -q
"""
import json
import os
import sys
from datetime import date, timedelta

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from backend.we_travel_service.app import models  # noqa: E402
from backend.we_travel_service.app import tour_availability as ta  # noqa: E402
from backend.we_travel_service.app.db_config import get_db  # noqa: E402
from backend.we_travel_service.app.next_departures import company_today  # noqa: E402
from backend.we_travel_service.app.routers.v1 import public_bookings  # noqa: E402

TODAY = date(2026, 12, 4)  # a Friday


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------
def test_parse_day_formats():
    assert ta.parse_day("2027-01-05") == date(2027, 1, 5)
    assert ta.parse_day("2027-01-05T00:00:00Z") == date(2027, 1, 5)
    assert ta.parse_day("01/05/2027") == date(2027, 1, 5)  # legacy MM/DD/YYYY departures
    assert ta.parse_day("2027-02-30") is None
    assert ta.parse_day("") is None and ta.parse_day(None) is None


def test_status_order_and_bookable_set():
    meta = {
        "operating_days": ["mon", "tue", "wed", "thu", "fri"],
        "closed_dates": ["2027-01-05"],  # Tuesday, normally open
        "open_dates": ["2027-01-09"],  # Saturday, normally closed
    }
    assert ta.day_status(meta, TODAY + timedelta(days=5), TODAY) == "notice"
    assert ta.day_status(meta, date(2027, 1, 4), TODAY) == "available"  # Monday
    assert ta.day_status(meta, date(2027, 1, 5), TODAY) == "closed"
    assert ta.day_status(meta, date(2027, 1, 9), TODAY) == "open"
    assert ta.day_status(meta, date(2027, 1, 10), TODAY) == "not_operating"  # Sunday
    # Closing wins over opening the same day.
    meta["open_dates"].append("2027-01-05")
    assert ta.day_status(meta, date(2027, 1, 5), TODAY) == "closed"
    assert ta.BOOKABLE == {"available", "open"}


def test_departures_restrict_and_open_dates_extend():
    meta = {"departures": [{"date": "2027-01-04", "capacity": 10}, {"date": "01/11/2027"}], "open_dates": ["2027-01-06"]}
    assert ta.day_status(meta, date(2027, 1, 4), TODAY) == "available"
    assert ta.day_status(meta, date(2027, 1, 11), TODAY) == "available"
    assert ta.day_status(meta, date(2027, 1, 5), TODAY) == "not_scheduled"
    assert ta.day_status(meta, date(2027, 1, 6), TODAY) == "open"


def test_no_rules_means_every_day_after_notice():
    assert ta.day_status({}, TODAY + timedelta(days=19), TODAY) == "notice"
    assert ta.day_status({}, TODAY + timedelta(days=20), TODAY) == "available"
    assert ta.day_status({"operating_days": "mon"}, date(2027, 1, 10), TODAY) == "available"  # junk ignored


def test_public_rules_payload():
    meta = {
        "operating_days": ["Sat", "mon"],
        "departures": [{"date": "2026-11-01"}],  # past, still returned (it restricts)
        "open_dates": ["2026-11-02", "2027-01-09"],
        "closed_dates": ["2027-01-05", "2027-01-05", "bad"],
    }
    rules = ta.public_rules(meta, TODAY)
    assert rules == {
        "leadDays": 20,
        "today": "2026-12-04",
        "earliestDate": "2026-12-24",
        "operatingDays": ["mon", "sat"],
        "departures": ["2026-11-01"],
        "openDates": ["2027-01-09"],
        "closedDates": ["2027-01-05"],
    }


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    ).execution_options(schema_translate_map={"we_travel": None})
    models.Base.metadata.create_all(engine, tables=[models.Destination.__table__, models.Trip.__table__, models.Tour.__table__])
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


@pytest.fixture()
def client(db):
    app = FastAPI()
    app.include_router(public_bookings.router, prefix="/public/bookings")
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


def _far(days: int) -> date:
    return company_today() + timedelta(days=days)


def _tour(db, meta: dict, slug="barcelona-modernisme", status=None) -> models.Trip:
    trip = models.Trip(
        id=f"t-{slug}", title="Barcelona Modernisme", slug=slug,
        status=status or models.TripStatus.ACTIVE, trip_metadata=json.dumps({"tripType": "tour", **meta}),
    )
    db.add(trip)
    db.commit()
    return trip


def test_availability_endpoint_is_fresh_and_resolves_site_slugs(client, db):
    closed = _far(40).isoformat()
    _tour(db, {"operating_days": ["mon"], "closed_dates": [closed]})
    for ref in ("barcelona-modernisme", "t-barcelona-modernisme", "barcelona-modernisme-t-barcelona-modernisme"):
        res = client.get(f"/public/bookings/availability/{ref}")
        assert res.status_code == 200, ref
        assert res.headers["cache-control"] == "no-store"
        assert res.json()["closedDates"] == [closed]
        assert res.json()["operatingDays"] == ["mon"]
    assert client.get("/public/bookings/availability/nope").status_code == 404


def test_availability_hides_drafts(client, db):
    _tour(db, {}, slug="draft-tour", status=models.TripStatus.DRAFT)
    assert client.get("/public/bookings/availability/draft-tour").status_code == 404


def _booking(day: date, **extra) -> dict:
    return {
        "tripSlug": "barcelona-modernisme", "name": "Ana Test", "email": "ana@example.com",
        "phone": "+34 600", "travelers": 2, "paymentMethod": "other", "tourDuration": "4h",
        "departureDate": day.isoformat(), **extra,
    }


def test_booking_on_a_closed_date_is_refused_before_a_departure_is_created(client, db):
    closed = _far(40)
    trip = _tour(db, {"closed_dates": [closed.isoformat()]})
    res = client.post("/public/bookings", json=_booking(closed))
    assert res.status_code == 409
    assert res.json()["detail"]["code"] == "date_closed"
    assert res.json()["detail"]["date"] == closed.isoformat()
    db.refresh(trip)
    assert trip.tours == []


def test_booking_on_a_day_the_tour_does_not_run_is_refused(client, db):
    day = _far(40)
    other = [k for k in ta.WEEKDAY_KEYS if k != ta.WEEKDAY_KEYS[day.weekday()]]
    _tour(db, {"operating_days": other})
    res = client.post("/public/bookings", json=_booking(day))
    assert res.status_code == 409
    assert res.json()["detail"]["code"] == "date_unavailable"


def test_ensure_open_lets_open_and_available_days_through():
    day = _far(40)
    weekday = ta.WEEKDAY_KEYS[day.weekday()]
    public_bookings._ensure_tour_date_open({"operating_days": [weekday]}, day.isoformat())
    public_bookings._ensure_tour_date_open({"operating_days": [], "open_dates": [day.isoformat()]}, day.isoformat())
    # Opened by hand on a day the weekly rule would close.
    other = [k for k in ta.WEEKDAY_KEYS if k != weekday]
    public_bookings._ensure_tour_date_open({"operating_days": other, "open_dates": [day.isoformat()]}, day.isoformat())
    # Unparseable dates are left to the existing checks.
    public_bookings._ensure_tour_date_open({"closed_dates": [day.isoformat()]}, "soon")

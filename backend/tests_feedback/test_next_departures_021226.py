"""Client feedback 02/12 §1.4 — "Next departures" only shows trips with a
future scheduled date: GET /public/tours?upcoming=true (app/next_departures.py).

Runs on a SQLite database (the we_travel schema mapped away), from the repo root:
    python -m pytest backend/tests_feedback/test_next_departures_021226.py -q
"""
import json
import os
import sys
from datetime import date, datetime, time, timedelta, timezone

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from backend.we_travel_service.app import models, next_departures as nd  # noqa: E402
from backend.we_travel_service.app.db_config import get_db  # noqa: E402
from backend.we_travel_service.app.routers.v1 import public_tours  # noqa: E402

UTC = timezone.utc
_TABLES = [
    models.Destination.__table__,
    models.Guide.__table__,
    models.Trip.__table__,
    models.Tour.__table__,
    models.TripPackage.__table__,
    models.Itinerary.__table__,
    models.Resource.__table__,
    models.TripTranslation.__table__,
]

# Real "today" (Madrid) so the backend's other date rules (trip_type_of, the
# public status) agree with the fixtures whenever the suite runs.
TODAY = nd.company_today()


def day(offset: int) -> date:
    return TODAY + timedelta(days=offset)


def at(offset: int, hour: int = 0) -> datetime:
    return datetime.combine(day(offset), time(hour), tzinfo=UTC)


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    ).execution_options(schema_translate_map={"we_travel": None})
    models.Base.metadata.create_all(engine, tables=_TABLES)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


@pytest.fixture()
def client(db):
    app = FastAPI()
    app.include_router(public_tours.router, prefix="/public/tours")
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


_n = [0]


def add_trip(db, slug, *, status="UPCOMING", departures=(), meta=None, start=None, end=None, title=None, price=2650):
    """A public trip with Tour rows: departures = [(dep_offset, ret_offset, status)]."""
    _n[0] += 1
    meta = {"packages": [{"name": "Std", "fullPrice": price}], **(meta or {})}
    trip = models.Trip(
        id=f"trip-{slug}", slug=slug, title=title or slug.replace("-", " ").title(),
        destination=f"City {_n[0]}", status=status, trip_metadata=json.dumps(meta),
        start_date=start, end_date=end, created_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=_n[0]),
    )
    db.add(trip)
    for i, (dep, ret, tour_status) in enumerate(departures):
        db.add(models.Tour(
            id=f"tour-{slug}-{i}", trip_id=trip.id, departure_date=at(dep), return_date=at(ret) if ret is not None else None,
            status=tour_status, available_slots=20, booked_slots=2,
        ))
    db.commit()
    return trip


def upcoming(client, **params):
    res = client.get("/public/tours", params={"site": "trip", "upcoming": "true", **params})
    assert res.status_code == 200, res.text
    return res.json()


def slugs(body):
    return [t["slug"] for t in body["data"]]


# ── Company "today" (Europe/Madrid) ──────────────────────────────────────────
@pytest.mark.parametrize("instant,expected", [
    (datetime(2026, 12, 2, 22, 59, tzinfo=UTC), date(2026, 12, 2)),   # 23:59 Madrid (CET)
    (datetime(2026, 12, 2, 23, 30, tzinfo=UTC), date(2026, 12, 3)),   # 00:30 Madrid, next day
    (datetime(2026, 7, 15, 21, 59, tzinfo=UTC), date(2026, 7, 15)),   # 23:59 Madrid (CEST)
    (datetime(2026, 7, 15, 22, 0, tzinfo=UTC), date(2026, 7, 16)),
    (datetime(2027, 3, 28, 0, 59, tzinfo=UTC), date(2027, 3, 28)),    # DST starts 01:00 UTC
    (datetime(2027, 10, 30, 22, 30, tzinfo=UTC), date(2027, 10, 31)),  # still CEST (+2)
    (datetime(2027, 10, 31, 23, 30, tzinfo=UTC), date(2027, 11, 1)),   # CET again (+1)
    (datetime(2026, 12, 2, 23, 30), date(2026, 12, 3)),               # naive = UTC
])
def test_company_today_is_the_madrid_calendar_day(instant, expected, monkeypatch):
    assert nd.company_today(instant) == expected
    # Same answer without a tz database (python:slim images may have none).
    import zoneinfo

    def no_tz(*a, **k):
        raise zoneinfo.ZoneInfoNotFoundError("no tz database")

    monkeypatch.setattr(zoneinfo, "ZoneInfo", no_tz)
    assert nd.company_today(instant) == expected


@pytest.mark.parametrize("value,expected", [
    ("2027-03-17", date(2027, 3, 17)), ("2027-03-17T00:00:00+00:00", date(2027, 3, 17)),
    (date(2027, 3, 17), date(2027, 3, 17)), (datetime(2027, 3, 17, 9, tzinfo=UTC), date(2027, 3, 17)),
    ("", None), (None, None), ("TBD", None), ("2027-02-30", None), ("17/03/2027", None),
])
def test_parse_day(value, expected):
    assert nd.parse_day(value) == expected


# ── The rule, through the endpoint ───────────────────────────────────────────
def test_only_trips_with_a_future_departure_are_listed(db, client):
    add_trip(db, "future", departures=[(30, 37, "scheduled")])
    add_trip(db, "confirmed", departures=[(45, 50, "confirmed")])
    add_trip(db, "past-only", departures=[(-40, -33, "scheduled")])
    add_trip(db, "departs-today", departures=[(0, 6, "scheduled")])
    add_trip(db, "in-progress", departures=[(-2, 4, "scheduled")])
    add_trip(db, "full-but-future", departures=[(90, 95, "scheduled")])
    db.query(models.Tour).filter(models.Tour.trip_id == "trip-full-but-future").update({"booked_slots": 20})
    db.commit()

    body = upcoming(client)
    assert slugs(body) == ["future", "confirmed", "full-but-future"]
    assert body["meta"]["total"] == 3
    first = body["data"][0]
    assert first["nextDepartureDate"] == day(30).isoformat()
    assert first["nextReturnDate"] == day(37).isoformat()
    assert [d["date"] for d in first["departures"]] == [day(30).isoformat()]


def test_past_departures_are_dropped_and_the_next_one_is_used(db, client):
    # Helsinki case (live data 02/12): a stale "scheduled" row from August plus the June edition.
    add_trip(db, "helsinki", departures=[(-102, -94, "scheduled"), (185, 193, "scheduled")])
    body = upcoming(client)
    item = body["data"][0]
    assert item["nextDepartureDate"] == day(185).isoformat()
    assert item["nextReturnDate"] == day(193).isoformat()
    assert [d["date"] for d in item["departures"]] == [day(185).isoformat()]


def test_cancelled_departures_and_trips_never_count(db, client):
    add_trip(db, "only-cancelled", departures=[(20, 25, "cancelled")], start=at(20), end=at(25))
    add_trip(db, "cancelled-then-scheduled", departures=[(20, 25, "cancelled"), (60, 65, "scheduled")])
    add_trip(db, "cancelled-trip", status="CANCELLED", departures=[(20, 25, "scheduled")])
    add_trip(db, "completed-row", departures=[(20, 25, "completed")])
    add_trip(db, "meta-cancelled", meta={"departures": [{"date": day(15).isoformat(), "status": "cancelled"}]})
    # A schedule-editor date that was cancelled as a Tour row stays cancelled.
    add_trip(db, "meta-dup-of-cancelled", departures=[(33, 38, "cancelled")],
             meta={"departures": [{"date": day(33).isoformat(), "capacity": 10}]})

    body = upcoming(client)
    assert slugs(body) == ["cancelled-then-scheduled"]
    assert body["data"][0]["nextDepartureDate"] == day(60).isoformat()
    assert [d["date"] for d in body["data"][0]["departures"]] == [day(60).isoformat()]


def test_past_completed_catalogue_and_hidden_trips_are_excluded(db, client):
    add_trip(db, "open", departures=[(10, 15, "scheduled")])
    add_trip(db, "status-past", status="PAST", departures=[(10, 15, "scheduled")])
    add_trip(db, "catalogue", meta={"tripOffered": "catalogue"}, departures=[(10, 15, "scheduled")])
    add_trip(db, "no-dates")
    add_trip(db, "estimate-only", meta={"months": ["June", "September"]})
    add_trip(db, "draft", status="DRAFT", departures=[(10, 15, "scheduled")])
    add_trip(db, "archived", status="ARCHIVED", departures=[(10, 15, "scheduled")])
    add_trip(db, "private", meta={"visibility": "private"}, departures=[(10, 15, "scheduled")])
    add_trip(db, "tours-site-only", meta={"tripType": "tour"}, departures=[(10, 15, "scheduled")])

    assert slugs(upcoming(client)) == ["open"]


def test_missing_or_invalid_dates_do_not_count(db, client):
    add_trip(db, "bad-meta-date", meta={"departures": [{"date": "TBD"}, {"date": "2027-02-30"}, {"date": ""}]})
    add_trip(db, "tour-without-date", departures=[])
    db.add(models.Tour(id="tour-nodate", trip_id="trip-tour-without-date", departure_date=None, status="scheduled", available_slots=10))
    add_trip(db, "meta-future", meta={"departures": [{"date": day(12).isoformat(), "capacity": 12}]})
    db.commit()

    body = upcoming(client)
    assert slugs(body) == ["meta-future"]
    item = body["data"][0]
    assert item["nextDepartureDate"] == day(12).isoformat()
    assert item["nextReturnDate"] is None
    assert item["departures"][0]["tourId"] is None


def test_trip_dates_count_when_no_departure_is_scheduled(db, client):
    # Copenhagen case (live data 02/12): wizard trip dates, no Manage-dates row.
    add_trip(db, "copenhagen", start=at(290), end=at(296))
    add_trip(db, "old-wizard-dates", start=at(-300), end=at(-294))
    add_trip(db, "starts-today", start=at(0), end=at(5))

    body = upcoming(client)
    assert slugs(body) == ["copenhagen"]
    assert body["data"][0]["nextDepartureDate"] == day(290).isoformat()
    assert body["data"][0]["nextReturnDate"] == day(296).isoformat()
    assert body["data"][0]["departures"] == []


def test_sorted_by_next_departure_then_title(db, client):
    add_trip(db, "c-late", departures=[(200, 205, "scheduled")])
    add_trip(db, "b-soon", title="Beta", departures=[(-50, -45, "scheduled"), (5, 9, "scheduled")])
    add_trip(db, "a-mid", start=at(100), end=at(104))
    add_trip(db, "d-soon", title="Alpha", meta={"departures": [{"date": day(5).isoformat()}]})

    assert slugs(upcoming(client)) == ["d-soon", "b-soon", "a-mid", "c-late"]


def test_limit_and_page_apply_after_the_filter(db, client):
    add_trip(db, "past", departures=[(-10, -5, "scheduled")])
    add_trip(db, "second", departures=[(20, 25, "scheduled")])
    add_trip(db, "first", departures=[(10, 15, "scheduled")])
    add_trip(db, "catalogue", meta={"tripOffered": "catalogue"})

    body = upcoming(client, limit=1)
    assert slugs(body) == ["first"]
    assert body["meta"] == {"total": 2, "page": None, "limit": 1}
    body = upcoming(client, limit=1, page=2)
    assert slugs(body) == ["second"]
    assert body["meta"] == {"total": 2, "page": 2, "limit": 1}


def test_madrid_midnight_boundary(db, client, monkeypatch):
    # 23:30 UTC on the UTC day D is already D+1 in Madrid: a departure on D+1
    # leaves "today" and is no longer a next departure; D+2 still is.
    utc_day = datetime.now(UTC).date()
    instant = datetime.combine(utc_day, time(23, 30), tzinfo=UTC)
    real = nd.company_today
    monkeypatch.setattr(nd, "company_today", lambda now=None: real(instant))
    assert nd.company_today() == utc_day + timedelta(days=1)

    for slug, offset in (("tomorrow-utc", 1), ("in-two-days", 2)):
        dep = datetime.combine(utc_day + timedelta(days=offset), time(0), tzinfo=UTC)
        add_trip(db, slug)
        db.add(models.Tour(id=f"tour-{slug}", trip_id=f"trip-{slug}", departure_date=dep, return_date=dep + timedelta(days=5),
                           status="scheduled", available_slots=10, booked_slots=0))
    db.commit()

    assert slugs(upcoming(client)) == ["in-two-days"]
    assert nd.select_upcoming(db.query(models.Trip).all(), utc_day)[0][1][0] == (utc_day + timedelta(days=1)).isoformat()


def test_translated_list_keeps_the_filtered_departures(db, client, monkeypatch):
    import backend.we_travel_service.app.utils.translator as tr

    monkeypatch.setattr(tr, "translate_trip_list_item", lambda db, item, lang: {**item, "title": "Traducido"})
    add_trip(db, "helsinki", departures=[(-102, -94, "scheduled"), (185, 193, "scheduled")])
    item = upcoming(client, lang="es")["data"][0]
    assert item["title"] == "Traducido"
    assert item["nextDepartureDate"] == day(185).isoformat()
    assert [d["date"] for d in item["departures"]] == [day(185).isoformat()]


# ── Other listings are unchanged ─────────────────────────────────────────────
def test_default_list_is_unchanged(db, client):
    add_trip(db, "helsinki", departures=[(-102, -94, "scheduled"), (185, 193, "scheduled")])
    add_trip(db, "past-only", departures=[(-40, -33, "scheduled")])
    add_trip(db, "catalogue", meta={"tripOffered": "catalogue"})

    for params in ({"site": "trip"}, {"site": "trip", "upcoming": "false"}):
        res = client.get("/public/tours", params=params)
        assert res.status_code == 200
        body = res.json()
        by_slug = {t["slug"]: t for t in body["data"]}
        assert set(by_slug) == {"helsinki", "past-only", "catalogue"}
        assert body["meta"]["total"] == 3
        assert all("nextDepartureDate" not in t for t in body["data"])
        # Same departures as before (past ones included) and the same types.
        assert [d["date"] for d in by_slug["helsinki"]["departures"]] == [day(-102).isoformat(), day(185).isoformat()]
        assert by_slug["past-only"]["tripType"] == "past"
        assert by_slug["catalogue"]["tripType"] == "catalogue"

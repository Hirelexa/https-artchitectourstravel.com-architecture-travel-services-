"""Agathe feedback (05/12/2026) — trip wizard "Itinerary Days" can be reordered.

PUT /trips/{id}/itinerary/reorder {"ids": [...]} hands the day numbers out again
in the new order, in one commit.

Runs on a SQLite database (the we_travel schema mapped away), from the repo root:
    python -m pytest backend/tests_feedback/test_itinerary_reorder_051226.py -q
"""
import json
import os
import sys

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from backend.we_travel_service.app import db_config, models  # noqa: E402
from backend.we_travel_service.app.db_config import get_db  # noqa: E402
from backend.we_travel_service.app.middleware import auth as auth_mw  # noqa: E402
from backend.we_travel_service.app.routers.v1 import trips as trips_router  # noqa: E402


@pytest.fixture()
def db(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    ).execution_options(schema_translate_map={"we_travel": None})
    for table in models.Base.metadata.sorted_tables:
        try:
            table.create(engine, checkfirst=True)
        except Exception:  # noqa: BLE001 - a few Postgres-only tables are not needed here
            pass
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(db_config, "SessionLocal", factory)
    session = factory()
    yield session
    session.close()


class FakeUser:
    id = "u-admin"
    email = "admin@example.com"
    role = "admin"
    is_active = True
    first_name = "Ada"
    last_name = "Admin"


def make_client(db, *, logged_in=True):
    app = FastAPI()
    app.include_router(trips_router.router, prefix="/trips")
    app.dependency_overrides[get_db] = lambda: db
    if logged_in:
        for name in ("get_current_user", "require_admin", "require_staff", "get_optional_user"):
            app.dependency_overrides[getattr(auth_mw, name)] = lambda: FakeUser()
    return TestClient(app)


def add_trip(db, slug, numbers):
    trip = models.Trip(id=f"trip-{slug}", slug=slug, title=slug.title(), destination="Lyon",
                       status="UPCOMING", trip_metadata=json.dumps({}))
    db.add(trip)
    for i, n in enumerate(numbers):
        db.add(models.Itinerary(id=f"{slug}-d{i}", trip_id=trip.id, day_number=n, title=f"Visit {i}",
                                description=f"Text {i}", overnight_city="Lyon"))
    db.commit()
    return trip


def order(client, trip_id):
    res = client.get(f"/trips/{trip_id}/itinerary")
    assert res.status_code == 200, res.text
    return [(d["day_number"], d["id"]) for d in res.json()]


def test_moves_a_day_and_keeps_its_content(db):
    client = make_client(db)
    add_trip(db, "south", [1, 2, 3])
    res = client.put("/trips/trip-south/itinerary/reorder", json={"ids": ["south-d2", "south-d0", "south-d1"]})
    assert res.status_code == 200, res.text
    assert [(d["day_number"], d["id"]) for d in res.json()] == [(1, "south-d2"), (2, "south-d0"), (3, "south-d1")]
    moved = next(d for d in res.json() if d["id"] == "south-d2")
    assert (moved["title"], moved["description"], moved["overnight_city"]) == ("Visit 2", "Text 2", "Lyon")
    # Persisted, not only returned.
    assert order(client, "trip-south") == [(1, "south-d2"), (2, "south-d0"), (3, "south-d1")]


def test_keeps_the_numbers_in_use(db):
    """A programme starting at Day 0 or with a gap keeps those numbers."""
    client = make_client(db)
    add_trip(db, "gap", [0, 1, 4])
    res = client.put("/trips/trip-gap/itinerary/reorder", json={"ids": ["gap-d1", "gap-d0", "gap-d2"]})
    assert res.status_code == 200, res.text
    assert order(client, "trip-gap") == [(0, "gap-d1"), (1, "gap-d0"), (4, "gap-d2")]


def test_duplicate_numbers_become_one_to_n(db):
    client = make_client(db)
    add_trip(db, "dup", [2, 2, 5])
    res = client.put("/trips/trip-dup/itinerary/reorder", json={"ids": ["dup-d2", "dup-d1", "dup-d0"]})
    assert res.status_code == 200, res.text
    assert order(client, "trip-dup") == [(1, "dup-d2"), (2, "dup-d1"), (3, "dup-d0")]


@pytest.mark.parametrize("ids", [
    ["lyon-d0", "lyon-d1"],                       # a day is missing
    ["lyon-d0", "lyon-d1", "lyon-d2", "other"],    # a day of another trip / unknown
    ["lyon-d0", "lyon-d0", "lyon-d1"],             # duplicated
])
def test_refuses_an_incomplete_list_and_changes_nothing(db, ids):
    client = make_client(db)
    add_trip(db, "lyon", [1, 2, 3])
    res = client.put("/trips/trip-lyon/itinerary/reorder", json={"ids": ids})
    assert res.status_code == 422, res.text
    assert order(client, "trip-lyon") == [(1, "lyon-d0"), (2, "lyon-d1"), (3, "lyon-d2")]


def test_unknown_trip_is_404(db):
    client = make_client(db)
    assert client.put("/trips/nope/itinerary/reorder", json={"ids": []}).status_code == 404


def test_reorder_is_not_taken_for_a_day_id(db):
    """The route must win over PUT /{trip_id}/itinerary/{itinerary_id}."""
    client = make_client(db)
    add_trip(db, "route", [1, 2])
    res = client.put("/trips/trip-route/itinerary/reorder", json={"ids": ["route-d1", "route-d0"]})
    assert res.status_code == 200 and isinstance(res.json(), list)


def test_needs_a_login(db):
    client = make_client(db, logged_in=False)
    add_trip(db, "auth", [1, 2])
    res = client.put("/trips/trip-auth/itinerary/reorder", json={"ids": ["auth-d1", "auth-d0"]})
    assert res.status_code in (401, 403)

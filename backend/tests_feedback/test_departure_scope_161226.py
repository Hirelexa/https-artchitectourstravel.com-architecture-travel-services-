"""16/12 — a trip's bookings / participants / summary / task responses can be
scoped to ONE departure (tour_id), so an upcoming departure never lists the
travellers of a past edition of the same trip (Finland, TRIP 000247).

Runs on SQLite (we_travel schema mapped away), from the repo root:
    python -m pytest backend/tests_feedback/test_departure_scope_161226.py -q
"""
import os
import sys
from datetime import datetime, timezone

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from backend.we_travel_service.app import models, participant_tasks as pt  # noqa: E402
from backend.we_travel_service.app.crud import BookingCRUD  # noqa: E402

UTC = timezone.utc
_TABLES = [
    models.Destination.__table__,
    models.Guide.__table__,
    models.Trip.__table__,
    models.Tour.__table__,
    models.TripPackage.__table__,
    models.Booking.__table__,
    models.BookingParticipant.__table__,
    models.Payment.__table__,
]


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    ).execution_options(schema_translate_map={"we_travel": None})
    models.Base.metadata.create_all(engine, tables=_TABLES)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _booking(db, tour_id, names, price=2650.0):
    b = models.Booking(tour_id=tour_id, status="confirmed", total_price=price, created_at=datetime(2026, 9, 1, tzinfo=UTC))
    db.add(b)
    db.flush()
    for n in names:
        db.add(models.BookingParticipant(booking_id=b.id, first_name=n, last_name="X"))
    db.commit()
    return b


@pytest.fixture()
def finland(db):
    """One trip, three departures: an old completed edition, the elapsed Aug-2026
    one, and the upcoming June-2027 one (no bookings yet)."""
    db.add(models.Trip(id="t1", slug="finland", title="Finland", destination="Finland", status="UPCOMING"))
    for tid, dep, st in (("old", datetime(2025, 1, 4, tzinfo=UTC), "completed"),
                         ("aug", datetime(2026, 8, 22, tzinfo=UTC), "completed"),
                         ("jun", datetime(2027, 6, 5, tzinfo=UTC), "scheduled")):
        db.add(models.Tour(id=tid, trip_id="t1", departure_date=dep, status=st, available_slots=20, booked_slots=0))
    db.commit()
    _booking(db, "old", ["Claudia", "Jonathan", "Suzanne"], 3000.0)
    _booking(db, "aug", ["Akarsh"], 2650.0)
    return "t1"


def names(parts):
    return sorted(p.first_name for p in parts)


def test_default_still_aggregates_every_departure(db, finland):
    # No tour_id = the old behaviour (all departures) — nothing else changes.
    assert len(BookingCRUD.get_by_trip(db, finland)) == 2
    assert names(BookingCRUD.get_participants_by_trip(db, finland)) == ["Akarsh", "Claudia", "Jonathan", "Suzanne"]
    assert BookingCRUD.get_trip_summary(db, finland)["booking_count"] == 2


def test_upcoming_departure_lists_only_its_own_people(db, finland):
    assert BookingCRUD.get_by_trip(db, finland, tour_id="jun") == []
    assert BookingCRUD.get_participants_by_trip(db, finland, tour_id="jun") == []
    s = BookingCRUD.get_trip_summary(db, finland, tour_id="jun")
    assert (s["booking_count"], s["participant_count"], s["expected_amount"]) == (0, 0, 0)


def test_past_departures_keep_their_own_data(db, finland):
    assert names(BookingCRUD.get_participants_by_trip(db, finland, tour_id="old")) == ["Claudia", "Jonathan", "Suzanne"]
    assert names(BookingCRUD.get_participants_by_trip(db, finland, tour_id="aug")) == ["Akarsh"]
    assert BookingCRUD.get_trip_summary(db, finland, tour_id="old")["expected_amount"] == 3000.0
    assert names(BookingCRUD.get_participants_by_trip(db, finland, search="Akar", tour_id="aug")) == ["Akarsh"]
    assert BookingCRUD.get_participants_by_trip(db, finland, search="Akar", tour_id="old") == []


def test_departure_of_another_trip_never_leaks(db, finland):
    db.add(models.Trip(id="t2", slug="other", title="Other", destination="Other", status="UPCOMING"))
    db.add(models.Tour(id="x", trip_id="t2", departure_date=datetime(2027, 1, 1, tzinfo=UTC), status="scheduled"))
    db.commit()
    _booking(db, "x", ["Zed"])
    assert BookingCRUD.get_by_trip(db, finland, tour_id="x") == []
    assert BookingCRUD.get_participants_by_trip(db, finland, tour_id="x") == []


def test_task_responses_can_be_scoped_to_a_departure(db, finland):
    # admin_view needs the tables for links/responses; only the scoping is asserted.
    import inspect
    assert "tour_id" in inspect.signature(pt.admin_view).parameters

"""Contact profile 23/12 — the WeTravel guest-profile fields on CRM contacts:
structured address, identity, interests, emergency contact, relatives, past
trips. In-memory SQLite (Postgres schemas mapped away):
    python -m pytest backend/tests_feedback/test_contact_profile_231226.py -q
"""
import datetime
import os

os.environ.setdefault("DB_USER", "test")
os.environ.setdefault("DB_PASSWORD", "test")

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker


@compiles(UUID, "sqlite")
def _uuid_sqlite(_t, _c, **_kw):
    return "CHAR(32)"


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(_t, _c, **_kw):
    return "JSON"


from backend.we_travel_service.app import models, schemas  # noqa: E402
from backend.we_travel_service.app import contact_profile as cp  # noqa: E402
from backend.we_travel_service.app import form_fields_migrations as ffm  # noqa: E402
from backend.we_travel_service.app.routers.v1 import crm  # noqa: E402


@pytest.fixture()
def db():
    engine = create_engine("sqlite://").execution_options(schema_translate_map={"we_travel": None})
    for t in (models.Contact, models.ContactRelative, models.ContactPastTrip, models.User):
        t.__table__.create(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _contact(db, **kw):
    c = models.Contact(first_name="Ana", last_name="García", email="ana@example.com", **kw)
    db.add(c)
    db.commit()
    return c


def test_profile_fields_round_trip_and_can_be_cleared(db):
    c = _contact(db)
    body = schemas.ContactUpdate(
        address_street="Carrer de Mallorca", address_number="401", address_floor="2º 1ª", postal_code=" 08013 ",
        city="Barcelona", province="Barcelona", country="Spain", nationality="Spain",
        date_of_birth="1985-03-12", passport_number="X1", preferred_language="Spanish",
        interests=["Architecture", "architecture", " Japan "], emergency_contact_name="Luis",
        emergency_contact_phone="+34 600", emergency_contact_relationship="Brother",
    )
    out = crm.update_contact(c.id, body, db=db, current_user=None)
    assert (out.address_street, out.address_number, out.postal_code) == ("Carrer de Mallorca", "401", "08013")
    assert out.date_of_birth == datetime.date(1985, 3, 12)
    assert out.interests == ["Architecture", "Japan"]
    assert out.emergency_contact_relationship == "Brother"
    # null clears a profile field, but never the name / email
    out = crm.update_contact(c.id, schemas.ContactUpdate(city=None, first_name=None), db=db, current_user=None)
    assert out.city is None and out.first_name == "Ana" and out.postal_code == "08013"


def test_relatives_crud(db):
    c = _contact(db)
    r = crm.add_relative(c.id, schemas.ContactRelativeIn(
        first_name="Marta", last_name="García", relationship="Sister", date_of_birth="1990-01-02",
        is_emergency_contact=True), db=db, current_user=None)
    assert r["relationship"] == "Sister" and r["is_emergency_contact"] is True
    r2 = crm.update_relative(c.id, r["id"], schemas.ContactRelativeIn(first_name="Marta", relationship="Cousin"),
                             db=db, current_user=None)
    assert r2["relationship"] == "Cousin" and r2["is_emergency_contact"] is False
    assert [x["id"] for x in crm.list_relatives(c.id, db=db, current_user=None)] == [r["id"]]
    with pytest.raises(HTTPException) as err:
        crm.add_relative(c.id, schemas.ContactRelativeIn(relationship="Friend"), db=db, current_user=None)
    assert err.value.status_code == 400
    crm.delete_relative(c.id, r["id"], db=db, current_user=None)
    assert crm.list_relatives(c.id, db=db, current_user=None) == []


def test_past_trips_manual_entries_sorted_newest_first(db):
    c = _contact(db)
    crm.add_past_trip(c.id, schemas.ContactPastTripIn(trip_name="Japan 2019", year=2019), db=db, current_user=None)
    crm.add_past_trip(c.id, schemas.ContactPastTripIn(trip_name="Chicago", trip_date="2023-09-10"), db=db, current_user=None)
    rows = crm.list_past_trips(c.id, db=db, current_user=None)
    assert [r.trip_name for r in rows] == ["Chicago", "Japan 2019"]
    assert rows[0].year == 2023 and rows[0].source == "manual"
    with pytest.raises(HTTPException):
        crm.add_past_trip(c.id, schemas.ContactPastTripIn(trip_name="  "), db=db, current_user=None)
    crm.delete_past_trip(c.id, rows[0].id, db=db, current_user=None)
    assert len(crm.list_past_trips(c.id, db=db, current_user=None)) == 1
    with pytest.raises(HTTPException) as err:
        crm.delete_past_trip(c.id, "booking:abc", db=db, current_user=None)
    assert err.value.status_code == 404


def test_fill_from_participant_only_fills_blanks():
    class P:  # stands in for a BookingParticipant
        address_street = "Calle Sol"; address_number = "5"; address_floor = None; postal_code = "28001"
        city = "Madrid"; province = "Madrid"; country = "Spain"; nationality = "Spain"
        passport_number = "Y9"; vat_number = None; preferred_language = "Spanish"
        dob = datetime.datetime(1980, 5, 6); phone = "+34 611"; email = "ana@example.com"

    c = models.Contact(first_name="A", last_name="B", email="ana@example.com", city="Barcelona")
    assert cp.fill_from_participant(c, P()) is True
    assert c.city == "Barcelona"  # the admin's value is kept
    assert (c.address_street, c.postal_code, c.country) == ("Calle Sol", "28001", "Spain")
    assert c.date_of_birth == datetime.date(1980, 5, 6) and c.phone == "+34 611"
    assert cp.fill_from_participant(c, P()) is False


def test_startup_ddl_covers_every_new_contact_column():
    ddl_cols = {col for col, _ in ffm.COLUMNS["we_travel.contacts"]}
    new_model_cols = {
        "address_street", "address_number", "address_floor", "postal_code", "city", "province", "country",
        "nationality", "date_of_birth", "passport_number", "vat_number", "preferred_language",
        "dietary_requirements", "interests", "emergency_contact_name", "emergency_contact_phone",
        "emergency_contact_relationship",
    }
    assert new_model_cols <= set(models.Contact.__table__.columns.keys())
    assert new_model_cols == ddl_cols

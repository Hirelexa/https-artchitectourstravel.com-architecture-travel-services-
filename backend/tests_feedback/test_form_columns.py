"""
Column-level checks for client feedback 23/11 §4 and §10 (follow-up B6).

Runs on an in-memory SQLite database (Postgres schemas mapped away), so it can
run anywhere:  python -m pytest backend/tests_feedback -q   (from the repo root)

1. Contact form → trip.inquiries: every form field lands in its own column,
   including Country (no default) and the new City field.
2. Booking → we_travel.users: first name, last name, phone and country are
   stored on the customer record; existing customers keep their data.
"""
import datetime
import importlib
import os

# The service config modules build (lazy) Postgres engines at import time.
os.environ.setdefault("DB_USER", "test")
os.environ.setdefault("DB_PASSWORD", "test")

from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker


@compiles(UUID, "sqlite")
def _uuid_sqlite(_type, _compiler, **_kw):  # test-only: Postgres types on SQLite
    return "CHAR(32)"


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(_type, _compiler, **_kw):
    return "JSON"

trip_models = importlib.import_module("backend.trip-service.app.models")
trip_schemas = importlib.import_module("backend.trip-service.app.schemas")
trip_crud = importlib.import_module("backend.trip-service.app.crud")


def _session(*tables, schemas=("trip", "we_travel")):
    engine = create_engine("sqlite://").execution_options(schema_translate_map={s: None for s in schemas})
    for table in tables:
        table.create(engine)
    return sessionmaker(bind=engine)()


def test_contact_form_fields_are_saved_in_their_columns():
    db = _session(trip_models.TripInquiry.__table__)
    payload = trip_schemas.InquiryCreateSchema(
        firstName="Ana",
        lastName="García",
        email="ana@example.com",
        phone="+34 612 345 678",
        country="Spain",
        city="Seville",
        destination="Seville",
        groupSize=6,
        inquiryType="Contact Inquiry",
        message="--- Tour & Request Details ---\nCountry: Spain\nCity: Seville",
        language="Spanish",
        subscribeNewsletter=True,
        preferredDate=datetime.date(2027, 3, 14),
        packageType="4h",
        duration="4 hours",
        interests="Mudéjar, contemporary",
        source="Tours Website · contact",
    )
    row = trip_crud.create_inquiry(db, payload, source="Trips Portal Inquiry")
    db.refresh(row)
    assert (row.first_name, row.last_name, row.email, row.phone) == ("Ana", "García", "ana@example.com", "+34 612 345 678")
    assert row.country == "Spain"
    assert row.city == "Seville"
    assert row.destination == "Seville"
    assert row.group_size == 6
    assert row.inquiry_type == "Contact Inquiry"
    assert row.language == "Spanish"
    assert row.subscribe_newsletter is True
    assert row.preferred_date == datetime.date(2027, 3, 14)
    assert (row.package_type, row.duration, row.interests) == ("4h", "4 hours", "Mudéjar, contemporary")
    assert row.source == "Tours Website · contact"  # the website's own label, not "Trips Portal Inquiry"
    serialized = trip_crud.serialize_inquiry(row)
    assert serialized["city"] == "Seville" and serialized["preferredDate"] == "2027-03-14"


def test_contact_form_without_country_or_city_and_unknown_source():
    db = _session(trip_models.TripInquiry.__table__)
    payload = trip_schemas.InquiryCreateSchema(
        firstName="Tom", lastName="Lee", email="tom@example.com", phone="", message="Hi",
        inquiryType="Contact Inquiry", language="English", source="Somewhere else",
    )
    row = trip_crud.create_inquiry(db, payload, source="Trips Portal Inquiry")
    assert row.country is None and row.city is None  # nothing preselected
    assert row.source == "Trips Portal Inquiry"  # unknown labels are not stored


def test_booking_customer_fields_are_saved_on_the_user():
    pb = importlib.import_module("backend.we_travel_service.app.routers.v1.public_bookings")
    wt_models = importlib.import_module("backend.we_travel_service.app.models")
    db = _session(wt_models.User.__table__)
    user = pb._get_or_create_guest(
        db, "Laura Martín", "laura@example.com",
        first_name="Laura", last_name="Martín", phone="+34 600 000 000", country="Spain",
    )
    assert (user.first_name, user.last_name, user.phone, user.country, user.full_name) == (
        "Laura", "Martín", "+34 600 000 000", "Spain", "Laura Martín",
    )
    # Existing customer: empty columns are filled, existing values are kept.
    again = pb._get_or_create_guest(db, "Laura M.", "laura@example.com", first_name="X", country="France")
    assert again.id == user.id and again.first_name == "Laura" and again.country == "Spain"

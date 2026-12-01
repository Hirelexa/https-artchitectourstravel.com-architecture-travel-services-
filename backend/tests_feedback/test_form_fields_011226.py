"""
Form fields 01/12 — "all form fields must be related to a field in our
database" (web forms AND payment forms).

Runs on an in-memory SQLite database (Postgres schemas mapped away), so it can
run anywhere:  python -m pytest backend/tests_feedback -q   (from the repo root)

1. person_fields helpers: dates (ISO / DD/MM/YYYY), age, billing fallback,
   admin-added CMS answers mapped onto real inquiry columns.
2. Enquiry forms -> trip.inquiries: structured address, date of birth,
   nationality, passport, VAT, company, profession and the privacy consent each
   land in their own column; the Club form's "notes" becomes the message.
3. Newsletter -> trip.newsletter_subscriptions keeps name / language / source.
4. Public booking form -> booking_participants / bookings / booking_addons.
5. Make Your Own Trip checkout -> mot_booking_passengers + billing columns.
6. The startup DDL covers every new model column (nothing only in the model).
"""
import datetime
import importlib
import os
import re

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

from backend.we_travel_service.app import person_fields as pf  # noqa: E402
from backend.we_travel_service.app import form_fields_migrations as ffm  # noqa: E402


def _session(*tables, schemas=("trip", "we_travel")):
    engine = create_engine("sqlite://").execution_options(schema_translate_map={s: None for s in schemas})
    for table in tables:
        table.create(engine)
    return sessionmaker(bind=engine)()


# ── 1. helpers ───────────────────────────────────────────────────────────────

def test_parse_date_accepts_iso_and_site_format():
    assert pf.parse_date("1985-03-12") == datetime.date(1985, 3, 12)
    assert pf.parse_date("1985-03-12T00:00:00Z") == datetime.date(1985, 3, 12)
    assert pf.parse_date("12/03/1985") == datetime.date(1985, 3, 12)
    assert pf.parse_date(datetime.datetime(2027, 4, 1, 10, 0)) == datetime.date(2027, 4, 1)
    assert pf.parse_date("31/02/1985") is None
    assert pf.parse_date("") is None and pf.parse_date(None) is None and pf.parse_date("soon") is None


def test_age_on_counts_whole_years():
    birth = datetime.date(1985, 3, 12)
    assert pf.age_on(birth, datetime.date(2027, 3, 11)) == 41
    assert pf.age_on(birth, datetime.date(2027, 3, 12)) == 42
    assert pf.age_on(None) is None


def test_billing_falls_back_to_the_lead_traveller_address():
    lead = {"address_street": "Carrer de Mallorca", "address_number": "401", "address_floor": None,
            "postal_code": "08013", "city": "Barcelona", "province": "Barcelona", "country": "Spain"}
    out = pf.billing_with_fallback(pf.billing_columns({}), lead, lead_name="Ana García", lead_vat="X123")
    assert out["billing_street"] == "Carrer de Mallorca" and out["billing_number"] == "401"
    assert out["billing_postal_code"] == "08013" and out["billing_country"] == "Spain"
    assert out["billing_name"] == "Ana García" and out["billing_vat_number"] == "X123"

    # A billing address that was sent is never replaced by the lead's.
    company = pf.billing_columns({"billingName": "Studio SL", "billingVatNumber": "ESB1",
                                  "billingStreet": "Gran Via", "billingCity": "Madrid", "billingCountry": "Spain"})
    out = pf.billing_with_fallback(company, lead, lead_name="Ana García")
    assert out["billing_street"] == "Gran Via" and out["billing_city"] == "Madrid"
    assert out["billing_postal_code"] is None  # not mixed with the lead's address
    assert out["billing_name"] == "Studio SL" and out["billing_vat_number"] == "ESB1"


def test_cms_answers_map_onto_inquiry_columns():
    cols = pf.inquiry_columns_from_fields({
        "postalCode": " 08013 ", "streetNumber": "401", "Floor": "2º 1ª", "dob": "12/03/1985",
        "favourite_destinations": ["Japan", "Chile"], "companyName": "Studio SL", "occupation": "Architect",
        "VAT": "ESB1", "shoeSize": "42", "nationality": "",
    })
    assert cols == {
        "postal_code": "08013", "address_number": "401", "address_floor": "2º 1ª",
        "date_of_birth": datetime.date(1985, 3, 12), "favorite_destinations": "Japan, Chile",
        "company": "Studio SL", "profession": "Architect", "vat_number": "ESB1",
    }
    assert pf.inquiry_columns_from_fields(None) == {}


# ── 2. enquiry forms ─────────────────────────────────────────────────────────

def test_enquiry_person_and_address_fields_have_their_own_columns():
    db = _session(trip_models.TripInquiry.__table__)
    payload = trip_schemas.InquiryCreateSchema(
        firstName="Ana", lastName="García", email="ana@example.com", phone="+34 612 345 678",
        country="Spain", city="Barcelona", destination="Japan", groupSize=2,
        inquiryType="Contact Inquiry", message="Hello", language="Spanish",
        addressStreet="Carrer de Mallorca", addressNumber="401", addressFloor="2º 1ª",
        postalCode="08013", province="Barcelona", dateOfBirth="12/03/1985",
        nationality="Spain", passportNumber="X1234567", vatNumber="12345678Z",
        company="Studio SL", profession="Architect", privacyConsent=True,
        fields={"postalCode": "99999", "favourite_destinations": "Chile"},
    )
    row = trip_crud.create_inquiry(db, payload, source="Trips Portal Inquiry")
    db.refresh(row)
    assert (row.address_street, row.address_number, row.address_floor) == ("Carrer de Mallorca", "401", "2º 1ª")
    assert (row.postal_code, row.city, row.province, row.country) == ("08013", "Barcelona", "Barcelona", "Spain")
    assert row.destination == "Japan"
    assert row.date_of_birth == datetime.date(1985, 3, 12)
    assert (row.nationality, row.passport_number, row.vat_number) == ("Spain", "X1234567", "12345678Z")
    assert (row.company, row.profession) == ("Studio SL", "Architect")
    assert row.privacy_consent is True and row.privacy_consent_at is not None
    # explicit field wins over the CMS answer with the same column; other CMS answers fill their column
    assert row.favorite_destinations == "Chile"

    out = trip_crud.serialize_inquiry(row)
    assert out["postalCode"] == "08013" and out["dateOfBirth"] == "1985-03-12" and out["privacyConsent"] is True


def test_enquiry_without_consent_box_stores_null_not_false():
    db = _session(trip_models.TripInquiry.__table__)
    row = trip_crud.create_inquiry(db, trip_schemas.InquiryCreateSchema(
        firstName="Bo", lastName="Kim", email="bo@example.com", phone="", inquiryType="Contact", message="Hi",
    ))
    assert row.privacy_consent is None and row.privacy_consent_at is None


def test_club_form_notes_become_the_message_and_profession_is_kept():
    db = _session(trip_models.TripInquiry.__table__)
    row = trip_crud.create_inquiry(db, trip_schemas.InquiryCreateSchema(
        firstName="Ana", lastName="Applicant", email="ana@example.com", phone="",
        destination="Club Membership", inquiryType="Club Membership Application",
        notes="Brutalism, Japan", profession="architect", city="Lisbon", interests="Brutalism, Japan",
    ))
    assert row.message == "Brutalism, Japan"  # was the default "Newsletter subscription request."
    assert (row.profession, row.city, row.interests) == ("architect", "Lisbon", "Brutalism, Japan")


def test_admin_can_edit_the_new_inquiry_columns():
    db = _session(trip_models.TripInquiry.__table__)
    row = trip_crud.create_inquiry(db, trip_schemas.InquiryCreateSchema(
        firstName="Ana", lastName="García", email="ana@example.com", phone="", inquiryType="Contact", message="Hi",
    ))
    trip_crud.update_inquiry(db, row, trip_schemas.InquiryUpdateSchema(
        postalCode="08013", dateOfBirth="1985-03-12", city="Barcelona", nationality=" ", packageType="4h",
    ))
    assert (row.postal_code, row.date_of_birth, row.city) == ("08013", datetime.date(1985, 3, 12), "Barcelona")
    assert row.nationality is None and row.package_type == "4h"


# ── 3. newsletter ────────────────────────────────────────────────────────────

def test_newsletter_subscription_keeps_name_language_and_source():
    db = _session(trip_models.NewsletterSubscription.__table__)
    sub, created = trip_crud.create_newsletter_subscription(
        db, "ana@example.com", first_name="Ana", language="Spanish", source="Trips Portal Newsletter")
    assert created and (sub.first_name, sub.language, sub.source) == ("Ana", "Spanish", "Trips Portal Newsletter")
    assert sub.consent_at is not None
    again, created = trip_crud.create_newsletter_subscription(db, "ana@example.com", first_name="Other", last_name="García")
    assert not created and again.first_name == "Ana" and again.last_name == "García"  # only empty columns filled


# ── 4. public booking form ───────────────────────────────────────────────────

def test_public_booking_participant_row_has_every_form_field():
    from backend.we_travel_service.app.routers.v1 import public_bookings as pb

    p = pb.PublicParticipant(
        firstName=" Ana ", lastName="García", email="ana@example.com", phone="+34 612",
        passportNumber="X1234567", dob="1985-03-12", nationality="Spain", vatNumber="12345678Z",
        addressStreet="Carrer de Mallorca", addressNumber="401", addressFloor="2º 1ª", postalCode="08013",
        city="Barcelona", province="Barcelona", country="Spain", preferredLanguage="Spanish",
        notes="Vegetarian", dietary="Vegetarian",
    )
    row = pb._participant_row(p)
    assert row["first_name"] == "Ana" and row["dob"] == datetime.date(1985, 3, 12)
    assert (row["address_street"], row["address_number"], row["postal_code"], row["country"]) == (
        "Carrer de Mallorca", "401", "08013", "Spain")
    assert (row["vat_number"], row["preferred_language"], row["notes"]) == ("12345678Z", "Spanish", "Vegetarian")

    legacy = pb._participant_row(pb.PublicParticipant(firstName="Bo", lastName="Kim", address="Main St 1, Lyon"))
    assert legacy["address_street"] == "Main St 1, Lyon"  # older one-line clients are not dropped any more


def test_booking_participant_and_addon_models_accept_the_columns():
    from backend.we_travel_service.app import models as wt

    db = _session(wt.Booking.__table__, wt.BookingParticipant.__table__, wt.BookingAddon.__table__,
                  schemas=("we_travel",))
    booking = wt.Booking(id="b1", total_price=100.0, balance_due=100.0, departure_date=datetime.date(2027, 4, 1),
                         tour_schedule="morning", start_time="10:00", tour_duration="4h", payment_method="bank",
                         payment_amount_type="full", billing_street="Gran Via", billing_postal_code="28013",
                         billing_city="Madrid", billing_country="Spain", newsletter_opt_in=False)
    db.add(booking)
    db.add(wt.BookingParticipant(booking_id="b1", first_name="Ana", last_name="García", vat_number="X",
                                 address_street="Gran Via", postal_code="28013", city="Madrid", country="Spain",
                                 preferred_language="Spanish", notes="n", is_lead=True))
    db.add(wt.BookingAddon(booking_id="b1", name="Single room", quantity=1, unit_price=1100.0, line_total=1100.0))
    db.commit()
    got = db.query(wt.Booking).one()
    assert got.departure_date == datetime.date(2027, 4, 1) and got.addon_lines[0].line_total == 1100.0
    assert got.participants[0].is_lead is True and got.participants[0].postal_code == "28013"


# ── 5. Make Your Own Trip checkout ───────────────────────────────────────────

def test_mot_checkout_passenger_columns_and_billing_fallback():
    from backend.we_travel_service.app import mot_service
    from backend.we_travel_service.app.schemas import mot_schemas as S

    req = S.MOTCheckoutRequest(
        quote_id="q1", buyer_name="Ana García", buyer_email="ana@example.com",
        passengers=[
            S.PassengerDetail(first_name="Bo", last_name="Kim", passport_number="P1"),
            S.PassengerDetail(first_name="Ana", last_name="García", email="ana@example.com", passport_number="P2",
                              date_of_birth=datetime.date(1985, 3, 12), nationality="Spain",
                              address_street="Carrer de Mallorca", address_number="401", postal_code="08013",
                              city="Barcelona", country="Spain"),
        ],
        privacy_consent=True, terms_accepted=True,
    )
    assert mot_service._mot_lead_index(req) == 1  # the buyer's email picks the lead traveller
    cols = mot_service._mot_passenger_columns(req.passengers[1])
    assert cols["date_of_birth"] == datetime.date(1985, 3, 12) and cols["postal_code"] == "08013"
    billing = mot_service._mot_billing(req)
    assert billing["billing_street"] == "Carrer de Mallorca" and billing["billing_name"] == "Ana García"


# ── 6. DDL covers the models ─────────────────────────────────────────────────

def test_startup_ddl_adds_every_new_column():
    """Production tables already exist, so create_all never adds a column:
    every new model column must be in the startup DDL with the same name."""
    from backend.we_travel_service.app import models as wt

    models_by_table = {
        "we_travel.bookings": wt.Booking,
        "we_travel.booking_participants": wt.BookingParticipant,
        "we_travel.mot_bookings": wt.MOTBooking,
        "trip.inquiries": trip_models.TripInquiry,
        "trip.newsletter_subscriptions": trip_models.NewsletterSubscription,
    }
    for table, columns in ffm.COLUMNS.items():
        model = models_by_table.get(table)
        if model is None:  # tours.inquiries (tours_service model, separate Base)
            continue
        for column, _sql_type in columns:
            assert column in model.__table__.columns, (table, column)
    must_be_added = {
        "we_travel.bookings": {"departure_date", "tour_schedule", "start_time", "billing_street",
                               "billing_postal_code", "terms_accepted_at", "privacy_consent_at", "newsletter_opt_in"},
        "we_travel.booking_participants": {"address_street", "postal_code", "vat_number", "notes", "is_lead"},
        "we_travel.mot_bookings": {"payment_method", "billing_street", "privacy_consent_at"},
        "trip.inquiries": {"address_street", "postal_code", "date_of_birth", "privacy_consent_at", "profession"},
        "trip.newsletter_subscriptions": {"first_name", "language", "consent_at"},
        "tours.inquiries": {"phone", "country", "privacy_consent_at"},
    }
    for table, names in must_be_added.items():
        assert names <= {c for c, _ in ffm.COLUMNS[table]}, table
    assert all(stmt.startswith("ALTER TABLE ") and "ADD COLUMN IF NOT EXISTS" in stmt for stmt in ffm.DDL)

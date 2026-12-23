"""Form fields 01/12 — "all form fields must be related to a field in our
database" (client DDBB requirement, web forms AND payment forms).

Adds one column per form field that used to be dropped, kept only inside a
JSON blob, or only written into a free-text message/notes field:

* trip.inquiries ........... structured address, date of birth, nationality,
                             passport / VAT number, company, profession,
                             privacy consent
* trip.newsletter_subscriptions  name, language, source, consent time
* tours.inquiries .......... phone, country, newsletter, privacy consent
                             (were only in extra_fields JSON)
* we_travel.bookings ....... chosen departure date, tour schedule / start
                             time / duration, payment method + amount type,
                             contact person, billing (invoice) details,
                             consents, customer comments
* we_travel.booking_participants  structured address, VAT number, notes,
                             preferred language, lead flag
* we_travel.mot_bookings ... payment method, billing details, consents
* new tables (created by create_all): we_travel.booking_addons,
  we_travel.mot_booking_passengers

Called at startup from the root main.py lifespan (the one production runs)
and from we_travel_service/app/app.py, always AFTER create_all. Every
statement runs in its own transaction and is idempotent (ADD COLUMN IF NOT
EXISTS; backfills only touch rows whose new column is still NULL).
"""
import json
import logging
import uuid

from sqlalchemy import text

logger = logging.getLogger("uvicorn.error")

_ADDRESS = [
    ("address_street", "VARCHAR(200)"),
    ("address_number", "VARCHAR(30)"),
    ("address_floor", "VARCHAR(60)"),
    ("postal_code", "VARCHAR(20)"),
]
_BILLING = [
    ("billing_name", "VARCHAR(200)"),
    ("billing_vat_number", "VARCHAR(60)"),
    ("billing_street", "VARCHAR(200)"),
    ("billing_number", "VARCHAR(30)"),
    ("billing_floor", "VARCHAR(60)"),
    ("billing_postal_code", "VARCHAR(20)"),
    ("billing_city", "VARCHAR(120)"),
    ("billing_province", "VARCHAR(120)"),
    ("billing_country", "VARCHAR(120)"),
]
_CONSENTS = [
    ("terms_accepted_at", "TIMESTAMPTZ"),
    ("privacy_consent_at", "TIMESTAMPTZ"),
    ("newsletter_opt_in", "BOOLEAN"),
]

COLUMNS = {
    "trip.inquiries": _ADDRESS + [
        ("province", "VARCHAR(120)"),
        ("date_of_birth", "DATE"),
        ("nationality", "VARCHAR(120)"),
        ("passport_number", "VARCHAR(40)"),
        ("vat_number", "VARCHAR(60)"),
        ("company", "VARCHAR(200)"),
        ("profession", "VARCHAR(120)"),
        ("privacy_consent", "BOOLEAN"),
        ("privacy_consent_at", "TIMESTAMPTZ"),
    ],
    "trip.newsletter_subscriptions": [
        ("first_name", "VARCHAR(120)"),
        ("last_name", "VARCHAR(120)"),
        ("language", "VARCHAR(60)"),
        ("source", "VARCHAR(80)"),
        ("consent_at", "TIMESTAMPTZ"),
    ],
    "tours.inquiries": [
        ("phone", "VARCHAR(60)"),
        ("country", "VARCHAR(120)"),
        ("subscribe_newsletter", "BOOLEAN"),
        ("privacy_consent", "BOOLEAN"),
        ("privacy_consent_at", "TIMESTAMPTZ"),
    ],
    "we_travel.bookings": [
        ("departure_date", "DATE"),
        ("tour_schedule", "VARCHAR(20)"),
        ("start_time", "VARCHAR(20)"),
        ("tour_duration", "VARCHAR(10)"),
        ("payment_amount_type", "VARCHAR(20)"),
        ("payment_method", "VARCHAR(30)"),
        ("contact_first_name", "VARCHAR(120)"),
        ("contact_last_name", "VARCHAR(120)"),
        ("contact_email", "VARCHAR(255)"),
        ("contact_phone", "VARCHAR(60)"),
        ("contact_country", "VARCHAR(120)"),
        ("customer_comments", "TEXT"),
    ] + _BILLING + _CONSENTS,
    "we_travel.booking_participants": [("vat_number", "VARCHAR(60)")] + _ADDRESS + [
        ("city", "VARCHAR(120)"),
        ("province", "VARCHAR(120)"),
        ("country", "VARCHAR(120)"),
        ("preferred_language", "VARCHAR(60)"),
        ("notes", "TEXT"),
        ("is_lead", "BOOLEAN"),
    ],
    "we_travel.mot_bookings": [("payment_method", "VARCHAR(30)")] + _BILLING + _CONSENTS,
    # Contact profile 23/12 (see contact_profile.py)
    "we_travel.contacts": _ADDRESS + [
        ("city", "VARCHAR(120)"),
        ("province", "VARCHAR(120)"),
        ("country", "VARCHAR(120)"),
        ("nationality", "VARCHAR(120)"),
        ("date_of_birth", "DATE"),
        ("passport_number", "VARCHAR(40)"),
        ("vat_number", "VARCHAR(60)"),
        ("preferred_language", "VARCHAR(60)"),
        ("dietary_requirements", "TEXT"),
        ("interests", "JSON"),
        ("emergency_contact_name", "VARCHAR(200)"),
        ("emergency_contact_phone", "VARCHAR(60)"),
        ("emergency_contact_relationship", "VARCHAR(60)"),
    ],
}

DDL = [
    f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {sql_type}"
    for table, columns in COLUMNS.items()
    for column, sql_type in columns
]

SQL_BACKFILLS = [
    # The departure the booking was attached to = the date the customer chose
    # (best record available for bookings made before departure_date existed).
    """
    UPDATE we_travel.bookings b
    SET departure_date = CAST(t.departure_date AS DATE)
    FROM we_travel.tours t
    WHERE b.tour_id = t.id AND b.departure_date IS NULL AND t.departure_date IS NOT NULL
    """,
    # Contact person of older bookings = the customer record.
    """
    UPDATE we_travel.bookings b
    SET contact_first_name = COALESCE(b.contact_first_name, u.first_name),
        contact_last_name = COALESCE(b.contact_last_name, u.last_name),
        contact_email = COALESCE(b.contact_email, u.email),
        contact_phone = COALESCE(b.contact_phone, u.phone),
        contact_country = COALESCE(b.contact_country, u.country)
    FROM we_travel.users u
    WHERE b.customer_id = u.id AND b.contact_email IS NULL
    """,
    # Payment method of older bookings = their first payment's method.
    """
    UPDATE we_travel.bookings b
    SET payment_method = sub.method
    FROM (
        SELECT DISTINCT ON (booking_id) booking_id, method
        FROM we_travel.payments
        WHERE booking_id IS NOT NULL AND method IS NOT NULL
        ORDER BY booking_id, created_at
    ) sub
    WHERE sub.booking_id = b.id AND b.payment_method IS NULL
    """,
    # Customer comments used to be appended to notes after this marker.
    r"""
    UPDATE we_travel.bookings
    SET customer_comments = btrim(split_part(substring(notes from 'Customer comments:\s*(.*)$'), E'\n\nCustom Answers:', 1))
    WHERE customer_comments IS NULL AND notes LIKE '%Customer comments:%'
    """,
]


def _load_json(raw):
    if raw is None:
        return None
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def _backfill_tours_inquiries(engine) -> int:
    """tours.inquiries phone / country / newsletter lived only in extra_fields."""
    done = 0
    with engine.begin() as conn:
        rows = conn.execute(text(
            "SELECT id, extra_fields FROM tours.inquiries "
            "WHERE extra_fields IS NOT NULL AND phone IS NULL AND country IS NULL AND subscribe_newsletter IS NULL"
        )).fetchall()
        for row_id, raw in rows:
            extra = _load_json(raw)
            if not isinstance(extra, dict):
                continue
            conn.execute(text(
                "UPDATE tours.inquiries SET phone = :phone, country = :country, "
                "subscribe_newsletter = :nl WHERE id = :id"
            ), {
                "id": row_id,
                "phone": (str(extra.get("phone") or "").strip()[:60] or None),
                "country": (str(extra.get("country") or "").strip()[:120] or None),
                "nl": bool(extra.get("subscribeNewsletter", False)),
            })
            done += 1
    return done


def _backfill_trip_inquiry_fields(engine) -> int:
    """Admin-added CMS answers whose key IS a column (e.g. the Tours newsletter
    page's favorite_destinations) were kept only in extra_fields.fields."""
    from backend.we_travel_service.app.person_fields import inquiry_columns_from_fields

    done = 0
    with engine.begin() as conn:
        rows = conn.execute(text(
            "SELECT id, extra_fields FROM trip.inquiries WHERE extra_fields LIKE '%\"fields\"%'"
        )).fetchall()
        for row_id, raw in rows:
            extra = _load_json(raw)
            fields = extra.get("fields") if isinstance(extra, dict) else None
            columns = inquiry_columns_from_fields(fields)
            if not columns:
                continue
            sets = ", ".join(f"{c} = COALESCE({c}, :{c})" for c in columns)
            conn.execute(text(f"UPDATE trip.inquiries SET {sets} WHERE id = :id"), {"id": row_id, **columns})
            done += 1
    return done


def _backfill_mot_passengers(engine) -> int:
    """One mot_booking_passengers row per traveller of passenger_details_json."""
    from backend.we_travel_service.app.person_fields import parse_date

    done = 0
    with engine.begin() as conn:
        rows = conn.execute(text(
            "SELECT b.id, b.passenger_details_json, b.customer_email FROM we_travel.mot_bookings b "
            "WHERE b.passenger_details_json IS NOT NULL AND NOT EXISTS "
            "(SELECT 1 FROM we_travel.mot_booking_passengers p WHERE p.mot_booking_id = b.id)"
        )).fetchall()
        for booking_id, raw, buyer_email in rows:
            passengers = _load_json(raw)
            if not isinstance(passengers, list):
                continue
            lead_index = next(
                (i for i, p in enumerate(passengers)
                 if isinstance(p, dict) and str(p.get("email") or "").strip().lower() == str(buyer_email or "").strip().lower()),
                0,
            )
            for i, p in enumerate(passengers):
                if not isinstance(p, dict):
                    continue
                conn.execute(text(
                    "INSERT INTO we_travel.mot_booking_passengers "
                    "(id, mot_booking_id, sort_order, is_lead, first_name, last_name, email, phone, "
                    " passport_number, date_of_birth, nationality, address_street) "
                    "VALUES (:id, :bid, :i, :lead, :fn, :ln, :email, :phone, "
                    " :passport, :dob, :nat, :street)"
                ), {
                    "id": str(uuid.uuid4()), "bid": booking_id, "i": i, "lead": i == lead_index,
                    "fn": str(p.get("first_name") or "")[:100] or "-",
                    "ln": str(p.get("last_name") or "")[:100] or "-",
                    "email": p.get("email") or None, "phone": p.get("phone") or None,
                    "passport": p.get("passport_number") or None,
                    "dob": parse_date(p.get("date_of_birth")),
                    "nat": p.get("nationality") or None,
                    "street": (str(p.get("address") or "")[:200] or None),
                })
            done += 1
    return done


def run_form_fields_migrations(engine) -> None:
    for stmt in DDL + SQL_BACKFILLS:
        try:
            with engine.begin() as conn:
                conn.execute(text(stmt))
        except Exception as exc:  # noqa: BLE001 - keep starting up, report what failed
            logger.warning("[Warning] Form fields 01/12 migration step skipped: %s -> %s",
                           " ".join(stmt.split())[:120], str(exc).splitlines()[0] if str(exc) else exc)
    from .contact_profile import backfill_contact_profiles
    for backfill in (_backfill_tours_inquiries, _backfill_trip_inquiry_fields, _backfill_mot_passengers,
                     backfill_contact_profiles):
        try:
            backfill(engine)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[Warning] Form fields 01/12 backfill %s skipped: %s", backfill.__name__, exc)

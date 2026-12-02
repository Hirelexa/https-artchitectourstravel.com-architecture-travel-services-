"""
Client feedback 02/12 §1.6 — "Create a unique, complete database. Forms must
comply with the database. Unique fields."

1. Club rule: one Architecture Trips Club application per email (any case /
   blanks). A repeat gets HTTP 409 {"detail": {"code": "club_already_registered",
   ...}} with no side effects; every other inquiry type may repeat.
2. A unique-index race (IntegrityError) becomes the same clean 409, never a 500.
3. Newsletter: one subscription per email ignoring case, idempotent 201.
4. Case-insensitive lookups that match the new indexes (users, discount codes).
5. Startup migration on a real PostgreSQL (pgserver; skipped when it isn't
   installed): every rule is created on clean data, SKIPPED (rows untouched)
   when the data violates it, created after the duplicates are merged, and a
   second run is a no-op.

Run from the repo root:  python -m pytest backend/tests_feedback -q
"""
import importlib
import os
import uuid

os.environ.setdefault("DB_USER", "test")
os.environ.setdefault("DB_PASSWORD", "test")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@compiles(UUID, "sqlite")
def _uuid_sqlite(_type, _compiler, **_kw):  # test-only: Postgres types on SQLite
    return "CHAR(32)"


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(_type, _compiler, **_kw):
    return "JSON"


trip_models = importlib.import_module("backend.trip-service.app.models")
trip_crud = importlib.import_module("backend.trip-service.app.crud")
trip_main = importlib.import_module("backend.trip-service.app.main")

from backend.database import get_db as trip_get_db  # noqa: E402
from backend.we_travel_service.app import unique_constraints_021226 as uq  # noqa: E402

CONTRACT_409 = {"detail": {
    "code": "club_already_registered",
    "message": "This email address is already registered for the Architecture Trips Club.",
}}

CLUB = {
    "firstName": "Maya", "lastName": "Lin", "email": "maya.lin@example.com", "phone": "",
    "destination": "Club Membership", "inquiryType": "Club Membership Application",
    "message": "Affiliation/Profession: architect", "profession": "architect",
    "city": "New York, USA", "interests": "Kahn", "language": "English",
}


# ── SQLite harness for the trip-service endpoints ───────────────────────────

@pytest.fixture()
def trip_api(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    ).execution_options(schema_translate_map={"trip": None, "we_travel": None})
    trip_models.TripInquiry.__table__.create(engine)
    trip_models.NewsletterSubscription.__table__.create(engine)
    Session = sessionmaker(bind=engine)

    def _db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    side_effects = []
    monkeypatch.setattr(trip_main, "_inquiry_hits", {})
    monkeypatch.setattr(trip_main, "send_inquiry_confirmation_email", lambda *a, **k: side_effects.append("confirmation"))
    monkeypatch.setattr(trip_main, "send_team_notification", lambda *a, **k: side_effects.append("team"))
    monkeypatch.setattr(trip_main, "send_welcome_email", lambda *a, **k: side_effects.append("welcome"))
    monkeypatch.setattr(trip_main, "enqueue_and_broadcast", lambda *a, **k: side_effects.append("webhook"))
    monkeypatch.setattr(trip_main, "_sync_inquiry_contact", lambda *a, **k: side_effects.append("crm"))
    trip_main.app.dependency_overrides[trip_get_db] = _db
    trip_main.app.dependency_overrides[trip_main.require_admin] = lambda: None
    client = TestClient(trip_main.app)  # no `with`: startup (init_db on Postgres) is not run
    try:
        yield client, engine, side_effects
    finally:
        trip_main.app.dependency_overrides.clear()


def _count(engine, sql):
    with engine.connect() as conn:
        return conn.execute(text(sql)).scalar()


# ── 1. club rule ─────────────────────────────────────────────────────────────

def test_club_predicate_matches_type_or_destination_in_any_case():
    assert uq.is_club_application("Club Membership Application", None)
    assert uq.is_club_application("  club MEMBERSHIP application ", "")
    assert uq.is_club_application("Contact", "Club Membership")
    assert not uq.is_club_application("Passport Registration", "Spain")
    assert not uq.is_club_application("Trips", None)
    assert uq.normalize_email("  Maya.Lin@Example.COM ") == "maya.lin@example.com"


@pytest.mark.parametrize("variant", [
    {"email": "Maya.Lin@Example.com"},
    {"email": "MAYA.LIN@EXAMPLE.COM"},
    {"inquiryType": "club membership application", "destination": None},
    {"inquiryType": "Contact", "destination": "Club Membership"},
])
def test_second_club_application_gets_409_without_side_effects(trip_api, variant):
    client, engine, side_effects = trip_api
    first = client.post("/api/v1/trip/inquiries", json=CLUB)
    assert first.status_code == 201, first.text
    rows = _count(engine, "SELECT count(*) FROM inquiries")
    side_effects.clear()

    again = client.post("/api/v1/trip/inquiries", json={**CLUB, **variant})

    assert again.status_code == 409
    assert again.json() == CONTRACT_409
    assert _count(engine, "SELECT count(*) FROM inquiries") == rows
    assert side_effects == []  # no emails, no CRM/Brevo sync, no webhook


def test_other_inquiry_types_may_repeat_for_the_same_email(trip_api):
    client, engine, _ = trip_api
    assert client.post("/api/v1/trip/inquiries", json=CLUB).status_code == 201
    for payload in (
        {**CLUB, "inquiryType": "Trips", "destination": "Japan"},
        {**CLUB, "inquiryType": "Trips", "destination": "Japan"},
        {**CLUB, "inquiryType": "Passport Registration", "destination": "Spain"},
        {**CLUB, "inquiryType": "Passport Registration", "destination": "Spain"},
    ):
        assert client.post("/api/v1/trip/inquiries", json=payload).status_code == 201
    assert _count(engine, "SELECT count(*) FROM inquiries") == 5


def test_club_application_for_a_new_email_is_accepted(trip_api):
    client, engine, side_effects = trip_api
    assert client.post("/api/v1/trip/inquiries", json=CLUB).status_code == 201
    other = client.post("/api/v1/trip/inquiries", json={**CLUB, "email": "kahn@example.com"})
    assert other.status_code == 201
    assert "crm" in side_effects and "confirmation" in side_effects


def test_admin_edit_cannot_create_a_second_club_application(trip_api, monkeypatch):
    client, engine, _ = trip_api
    assert client.post("/api/v1/trip/inquiries", json=CLUB).status_code == 201
    contact = client.post("/api/v1/trip/inquiries", json={**CLUB, "inquiryType": "Trips", "destination": "Japan"})
    with engine.connect() as conn:
        other_id = conn.execute(text("SELECT id FROM inquiries WHERE inquiry_type = 'Trips'")).scalar()
    assert contact.status_code == 201
    # SQLite stores the UUID as 32 hex chars; Postgres takes the path string as is.
    real_get = trip_crud.get_inquiry_by_id
    monkeypatch.setattr(trip_crud, "get_inquiry_by_id", lambda db, i: real_get(db, uuid.UUID(str(i))))
    edit = client.put(f"/api/v1/trip/inquiries/{uuid.UUID(hex=str(other_id))}",
                      json={"inquiryType": "Club Membership Application"})
    assert edit.status_code == 409
    assert edit.json() == {"detail": CONTRACT_409["detail"]["message"]}  # admin UI shows detail as text


def test_admin_can_still_edit_club_duplicates_that_predate_the_rule(trip_api, monkeypatch):
    client, engine, _ = trip_api
    db = sessionmaker(bind=engine)()
    rows = []
    for email in ("old@example.com", "OLD@example.com"):  # legacy duplicates (no index yet)
        row = trip_models.TripInquiry(first_name="O", last_name="L", email=email, phone="",
                                      inquiry_type="Club Membership Application", destination="Club Membership",
                                      message="m", language="English", subscribe_newsletter=False)
        db.add(row)
        db.commit()
        rows.append(row.id)
    real_get = trip_crud.get_inquiry_by_id
    monkeypatch.setattr(trip_crud, "get_inquiry_by_id", lambda db, i: real_get(db, uuid.UUID(str(i))))
    edit = client.put(f"/api/v1/trip/inquiries/{rows[1]}", json={"status": "In Progress"})
    assert edit.status_code == 200, edit.text
    moved = client.put(f"/api/v1/trip/inquiries/{rows[1]}", json={"email": "new@example.com"})
    assert moved.status_code == 200, moved.text  # moving the duplicate to a free email is fine
    back = client.put(f"/api/v1/trip/inquiries/{rows[1]}", json={"email": "Old@Example.com"})
    assert back.status_code == 409


# ── 2. IntegrityError race → 409 ─────────────────────────────────────────────

def test_unique_index_race_becomes_409_not_500(trip_api, monkeypatch):
    client, engine, side_effects = trip_api
    with engine.begin() as conn:  # SQLite twin of uq_trip_inquiries_club_email_ci
        conn.execute(text(
            "CREATE UNIQUE INDEX uq_trip_inquiries_club_email_ci ON inquiries (lower(trim(email))) "
            "WHERE lower(trim(coalesce(inquiry_type, ''))) = 'club membership application' "
            "OR lower(trim(coalesce(destination, ''))) = 'club membership'"
        ))
    assert client.post("/api/v1/trip/inquiries", json=CLUB).status_code == 201
    # The pre-check loses the race: the other request committed in between.
    monkeypatch.setattr(trip_crud, "club_application_for_email", lambda *a, **k: None)
    side_effects.clear()
    raced = client.post("/api/v1/trip/inquiries", json={**CLUB, "email": "MAYA.LIN@example.com"})
    assert raced.status_code == 409
    assert raced.json() == CONTRACT_409
    assert side_effects == []
    assert _count(engine, "SELECT count(*) FROM inquiries") == 1


def test_violated_constraint_reads_the_index_name_from_the_error():
    class Diag:
        constraint_name = "uq_trip_newsletter_email_ci"

    class Orig(Exception):
        diag = Diag()

    class Err(Exception):
        orig = Orig("duplicate key")

    assert uq.violated_constraint(Err()) == "uq_trip_newsletter_email_ci"

    class Sqlite(Exception):
        orig = Exception("UNIQUE constraint failed: index 'uq_trip_inquiries_club_email_ci'")

    assert uq.violated_constraint(Sqlite()) == uq.CLUB_INDEX


# ── 3. newsletter ────────────────────────────────────────────────────────────

def test_newsletter_is_one_row_per_email_ignoring_case_and_idempotent(trip_api):
    client, engine, side_effects = trip_api
    for email in ("news@example.com", "News@Example.com", "NEWS@EXAMPLE.COM"):
        r = client.post("/api/v1/trip/newsletter", json={"email": email, "firstName": "Nora"})
        assert r.status_code == 201 and r.json() == {"status": "subscribed"}
    assert _count(engine, "SELECT count(*) FROM newsletter_subscriptions") == 1
    assert side_effects.count("welcome") == 1  # welcome email only for the first


def test_newsletter_race_returns_the_existing_subscription(trip_api, monkeypatch):
    _, engine, _ = trip_api
    with engine.begin() as conn:  # SQLite twin of uq_trip_newsletter_email_ci
        conn.execute(text("CREATE UNIQUE INDEX uq_trip_newsletter_email_ci ON newsletter_subscriptions (lower(trim(email)))"))
    db = sessionmaker(bind=engine)()
    existing, created = trip_crud.create_newsletter_subscription(db, "race@example.com")
    assert created
    real = trip_crud.get_newsletter_subscription
    calls = {"n": 0}

    def lost_race(db_, email):  # first lookup misses (other request not visible yet)
        calls["n"] += 1
        return None if calls["n"] == 1 else real(db_, email)

    monkeypatch.setattr(trip_crud, "get_newsletter_subscription", lost_race)
    sub, created = trip_crud.create_newsletter_subscription(db, "RACE@example.com", first_name="Ra")
    assert created is False and sub.id == existing.id and sub.first_name == "Ra"
    assert _count(engine, "SELECT count(*) FROM newsletter_subscriptions") == 1


# ── 4. case-insensitive lookups matching the indexes ────────────────────────

def test_user_and_discount_lookups_are_case_insensitive():
    from backend.we_travel_service.app import crud as wcrud, models as wt

    engine = create_engine("sqlite://").execution_options(schema_translate_map={"we_travel": None})
    wt.User.__table__.create(engine)
    db = sessionmaker(bind=engine)()
    db.add(wt.User(id="u1", email="ana@example.com"))
    db.commit()
    assert wcrud.UserCRUD.get_by_email(db, "Ana@Example.COM ").id == "u1"
    assert wcrud.UserCRUD.get_by_email(db, "ana@example.com").id == "u1"
    assert wcrud.UserCRUD.get_by_email(db, "") is None
    assert wcrud.UserCRUD.get_by_email(db, "other@example.com") is None


def test_trip_ref_owner_ignores_case_and_blanks():
    from backend.we_travel_service.app import crud as wcrud, models as wt

    engine = create_engine("sqlite://").execution_options(schema_translate_map={"we_travel": None})
    wt.Destination.__table__.create(engine)
    wt.Trip.__table__.create(engine)
    db = sessionmaker(bind=engine)()
    db.add(wt.Trip(id="t1", title="Japan", trip_ref="T2703_Japón "))
    db.commit()
    assert wcrud.TripCRUD.trip_ref_owner(db, "t2703_japón").id == "t1"
    assert wcrud.TripCRUD.trip_ref_owner(db, "t2703_japón", exclude_id="t1") is None


def test_model_drift_sets_and_index_names():
    sets = uq.model_unique_sets()
    assert ("we_travel", "trips", ("slug",)) in sets
    assert ("trip", "newsletter_subscriptions", ("email",)) in sets
    assert ("we_travel", "cms_sections", ("page_id", "section_key")) in sets
    assert all(schema in uq.SCHEMAS for schema, _, _ in sets)
    long_name = uq.drift_index_name("we_travel", "form_newsletter_field_translations", ("field_id", "language"))
    assert len(long_name) <= 63
    assert uq.drift_index_name("we_travel", "trips", ("slug",)) == "uq_we_travel_trips_slug"


def test_every_planned_index_has_a_violation_check_and_ddl():
    for c in uq.PLANNED_UNIQUE:
        assert c.ddl().startswith(f"CREATE UNIQUE INDEX IF NOT EXISTS {c.name} ON {c.schema}.{c.table}")
        assert "HAVING count(*) > 1" in c.violations_sql()
        assert len(c.name) <= 63
    names = [c.name for c in uq.PLANNED_UNIQUE]
    assert len(names) == len(set(names))


# ── 5. startup migration on a real PostgreSQL ───────────────────────────────

_PG_TABLES = """
CREATE SCHEMA IF NOT EXISTS trip; CREATE SCHEMA IF NOT EXISTS we_travel; CREATE SCHEMA IF NOT EXISTS brevo;
CREATE TABLE trip.inquiries (id varchar PRIMARY KEY, email varchar NOT NULL, inquiry_type varchar, destination varchar);
CREATE TABLE trip.newsletter_subscriptions (id varchar PRIMARY KEY, email varchar NOT NULL);
CREATE TABLE we_travel.trips (id varchar PRIMARY KEY, trip_ref varchar);
CREATE TABLE we_travel.users (id varchar PRIMARY KEY, email varchar);
CREATE TABLE we_travel.contacts (id varchar PRIMARY KEY, email varchar);
CREATE TABLE brevo.contacts (id varchar PRIMARY KEY, email varchar NOT NULL);
CREATE TABLE we_travel.discounts (id varchar PRIMARY KEY, code varchar);
CREATE TABLE we_travel.payments (id varchar PRIMARY KEY, idempotency_key varchar);
CREATE TABLE we_travel.mot_bookings (id varchar PRIMARY KEY, reference varchar);
CREATE TABLE we_travel.booking_participants (id varchar PRIMARY KEY, booking_id varchar);
"""

# One violating pair per planned rule (case / blank variants of the same key).
_VIOLATIONS = {
    uq.CLUB_INDEX: ("trip.inquiries", "email, inquiry_type, destination",
                    ["'a@x.com', 'Club Membership Application', NULL", "' A@X.com', 'Contact', 'Club Membership'"]),
    uq.NEWSLETTER_INDEX: ("trip.newsletter_subscriptions", "email", ["'n@x.com'", "'N@X.COM'"]),
    "uq_we_travel_trips_trip_ref_ci": ("we_travel.trips", "trip_ref", ["'TRIP 1'", "'trip 1 '"]),
    "uq_we_travel_users_email_ci": ("we_travel.users", "email", ["'u@x.com'", "'U@x.com'"]),
    "uq_we_travel_contacts_email_ci": ("we_travel.contacts", "email", ["'c@x.com'", "'C@x.com'"]),
    "uq_brevo_contacts_email_ci": ("brevo.contacts", "email", ["'b@x.com'", "'B@x.com'"]),
    "uq_we_travel_discounts_code_ci": ("we_travel.discounts", "code", ["'WINTER'", "'winter'"]),
    "uq_we_travel_payments_idempotency_key": ("we_travel.payments", "idempotency_key", ["'k1'", "'k1'"]),
    "uq_we_travel_mot_bookings_reference": ("we_travel.mot_bookings", "reference", ["'MOT-AAAAAA'", "'MOT-AAAAAA'"]),
}


@pytest.fixture(scope="module")
def pg_engine(tmp_path_factory):
    pgserver = pytest.importorskip("pgserver")
    srv = pgserver.get_server(str(tmp_path_factory.mktemp("pg_unique_021226")), cleanup_mode="stop")
    engine = create_engine(srv.get_uri())
    yield engine
    engine.dispose()


@pytest.fixture()
def pg(pg_engine):
    with pg_engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS trip CASCADE; DROP SCHEMA IF EXISTS we_travel CASCADE; "
                          "DROP SCHEMA IF EXISTS brevo CASCADE; DROP SCHEMA IF EXISTS tours CASCADE;"))
        conn.execute(text(_PG_TABLES))
    return pg_engine


def _rows(engine):
    with engine.connect() as conn:
        return {table: conn.execute(text(f"SELECT count(*) FROM {table}")).scalar()
                for table, _, _ in _VIOLATIONS.values()} | {
            "we_travel.booking_participants": conn.execute(text("SELECT count(*) FROM we_travel.booking_participants")).scalar()}


def _index_exists(engine, name):
    with engine.connect() as conn:
        return conn.execute(text("SELECT count(*) FROM pg_indexes WHERE indexname = :n"), {"n": name}).scalar() == 1


def test_pg_clean_data_creates_every_rule_and_rerun_is_noop(pg):
    first = {s.constraint.name: s.state for s in uq.run_unique_constraints_migrations(pg)}
    for c in uq.PLANNED_UNIQUE:
        assert first[c.name] == "created", (c.name, first[c.name])
    assert first["nn_booking_participants_booking_id"] == "created"
    second = uq.run_unique_constraints_migrations(pg)
    assert {s.state for s in second} <= {"present", "missing_table", "missing_column"}
    assert not [s for s in second if s.state == "created"]


def test_pg_violations_are_skipped_and_no_row_changes(pg):
    with pg.begin() as conn:
        for table, cols, values in _VIOLATIONS.values():
            for v in values:
                conn.execute(text(f"INSERT INTO {table} (id, {cols}) VALUES ('{uuid.uuid4()}', {v})"))
        conn.execute(text("INSERT INTO we_travel.booking_participants (id, booking_id) VALUES ('p1', NULL)"))
    before = _rows(pg)

    statuses = {s.constraint.name: s for s in uq.run_unique_constraints_migrations(pg)}

    for name in _VIOLATIONS:
        assert statuses[name].state == "violations", (name, statuses[name].state)
        assert statuses[name].groups == 1 and statuses[name].rows == 2
        assert not _index_exists(pg, name)
    assert statuses["nn_booking_participants_booking_id"].state == "violations"
    assert _rows(pg) == before  # nothing deleted / rewritten
    with pg.connect() as conn:
        assert sorted(conn.execute(text("SELECT email FROM trip.newsletter_subscriptions")).scalars().all()) == [
            "N@X.COM", "n@x.com"]

    # the read-only inspection used by the report lists the offending ids
    report = {s.constraint.name: s for s in uq.inspect_all(pg, samples=5)}
    dup_key, n, ids = report[uq.CLUB_INDEX].samples[0]
    assert dup_key == "a@x.com" and n == 2 and len(ids.split(", ")) == 2

    # after a manual merge the next start creates them
    with pg.begin() as conn:
        for table, cols, values in _VIOLATIONS.values():
            first_col = cols.split(",")[0]
            conn.execute(text(f"DELETE FROM {table} WHERE id = (SELECT id FROM {table} ORDER BY {first_col} LIMIT 1)"))
        conn.execute(text("DELETE FROM we_travel.booking_participants WHERE booking_id IS NULL"))
    after = {s.constraint.name: s.state for s in uq.run_unique_constraints_migrations(pg)}
    for name in _VIOLATIONS:
        assert after[name] == "created", (name, after[name])


def test_pg_club_index_only_covers_club_applications(pg):
    uq.run_unique_constraints_migrations(pg)
    with pg.begin() as conn:
        for _ in range(3):  # contact / passport enquiries repeat freely
            conn.execute(text("INSERT INTO trip.inquiries (id, email, inquiry_type) VALUES (:i, 'r@x.com', 'Trips')"),
                         {"i": str(uuid.uuid4())})
        conn.execute(text("INSERT INTO trip.inquiries (id, email, inquiry_type) VALUES ('c1', 'r@x.com', "
                          "'Club Membership Application')"))
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError) as err:
        with pg.begin() as conn:
            conn.execute(text("INSERT INTO trip.inquiries (id, email, destination) VALUES ('c2', ' R@X.com', "
                              "'club membership')"))
    assert uq.violated_constraint(err.value) == uq.CLUB_INDEX


def test_pg_model_drift_unique_is_created_when_clean_and_skipped_when_not(pg):
    with pg.begin() as conn:
        conn.execute(text("ALTER TABLE we_travel.trips ADD COLUMN slug varchar"))
        conn.execute(text("INSERT INTO we_travel.trips (id, slug) VALUES ('t1', 'a'), ('t2', 'a')"))
    name = uq.drift_index_name("we_travel", "trips", ("slug",))
    first = {s.constraint.name: s for s in uq.run_unique_constraints_migrations(pg)}
    assert first[name].state == "violations" and not _index_exists(pg, name)
    with pg.begin() as conn:
        conn.execute(text("UPDATE we_travel.trips SET slug = 'b' WHERE id = 't2'"))
    second = {s.constraint.name: s for s in uq.run_unique_constraints_migrations(pg)}
    assert second[name].state == "created" and _index_exists(pg, name)

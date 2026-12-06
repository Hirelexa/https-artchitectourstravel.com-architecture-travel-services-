"""03/12 — the trips Reviews section also shows the Tours site testimonials
(tours.reviews), because the trips table only holds the four 2020 Japan
reviews. Real rows only: ordered by the date they were entered (never shown as
a review date), the Japan twins shown once with the tours copy's author name,
switchable in Admin → Company & email settings → Reviews. Since the client's
06/12 request ("only travel reviews") the switch is OFF by default
(``showTourReviews``); these tests turn it on.

Runs on in-memory SQLite with ``we_travel`` and ``tours`` attached."""
import json
import os
import sys
from datetime import datetime, timezone

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from backend.we_travel_service.app import models, site_settings  # noqa: E402
from backend.we_travel_service.app.db_config import get_db  # noqa: E402
from backend.we_travel_service.app.middleware.auth import get_optional_user, require_staff  # noqa: E402
from backend.we_travel_service.app.routers.v1 import site_reviews  # noqa: E402

JAPAN = "Voyage très bien organisé malgré le contexte. Le timing était respecté à la lettre."
JAPAN_DAMAGED = "Voyage tr�s bien organis� malgr� le contexte. Le timing �tait respect� � la lettre."


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(site_reviews, "fetch_google_reviews", lambda: None)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _attach(dbapi_conn, _rec):
        dbapi_conn.execute("ATTACH DATABASE ':memory:' AS we_travel")
        dbapi_conn.execute("ATTACH DATABASE ':memory:' AS tours")

    models.Base.metadata.create_all(engine, tables=[models.SiteReview.__table__, models.SiteSetting.__table__])
    Session = sessionmaker(bind=engine)
    db = Session()
    # Trips table as in production: the Japan review, damaged accents, no author.
    db.add(models.SiteReview(id="m1", trip_title="Trip to Japan", month="March", year=2020, content=JAPAN_DAMAGED,
                             created_at=datetime(2026, 8, 3, tzinfo=timezone.utc), sort_order=1, is_active=True))
    db.commit()
    db.execute(text(
        "CREATE TABLE tours.reviews (id INTEGER PRIMARY KEY, context_type TEXT NOT NULL, context_location TEXT, "
        "author_name TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT)"
    ))
    rows = [
        (13, "Trip", "Japan (March 2020)", "J. Grimaux", JAPAN, "2026-08-07T10:00:00+00:00"),
        (8, "Congress", "London", "Senior Manager", "Huge thanks to all of you for your fantastic work last week.", "2026-07-27T10:00:00+00:00"),
        (34, "Architectural Tour Madrid", None, "Connor", "We had a great time in Madrid - it was an experience to remember.", "2026-11-12T10:00:00+00:00"),
        (44, "Architectural Tour Tokyo", None, "Duncan", "We had our tour with Roberto and it was great! He was very knowledgeable.", "2026-11-18T12:33:19+00:00"),
        (45, "Architectural Tour Paris", None, "Empty", "   ", "2026-11-19T10:00:00+00:00"),
    ]
    for r in rows:
        db.execute(text("INSERT INTO tours.reviews VALUES (:i, :c, :l, :a, :b, :t)"),
                   dict(zip("iclabt", r)))
    db.commit()
    site_settings._cache.clear()

    app = FastAPI()
    app.include_router(site_reviews.router, prefix="/site-reviews")

    def _db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_optional_user] = lambda: None
    app.dependency_overrides[require_staff] = lambda: object()
    tc = TestClient(app)
    tc.db = db
    yield tc
    db.close()
    site_settings._cache.clear()


def _setting(db, value):
    db.add(models.SiteSetting(key="reviews", value_json=json.dumps(value)))
    db.commit()
    site_settings._cache.clear()


ON = {"order": "newest", "showTourReviews": True}


def test_tour_testimonials_shown_newest_entered_first_before_2020(client):
    _setting(client.db, ON)
    body = client.get("/site-reviews").json()
    assert [r["id"] for r in body] == ["tours-44", "tours-34", "tours-8", "m1"]
    tokyo = body[0]
    assert tokyo["source"] == "tours" and tokyo["author_name"] == "Duncan"
    assert tokyo["trip_title"] == "Architectural Tour Tokyo"
    assert tokyo["month"] is None and tokyo["year"] is None  # no invented review date
    assert body[2]["trip_title"] == "Congress · London"


def test_japan_twin_shown_once_with_its_author_name(client):
    _setting(client.db, ON)
    body = client.get("/site-reviews").json()
    japan = [r for r in body if "contexte" in r["content"] or "contexte" in r["content"].replace("�", "e")]
    assert len(japan) == 1 and japan[0]["id"] == "m1"
    assert japan[0]["author_name"] == "J. Grimaux"
    assert japan[0]["year"] == 2020 and japan[0]["month"] == "March"


def test_blank_testimonials_are_skipped(client):
    _setting(client.db, ON)
    assert "tours-45" not in {r["id"] for r in client.get("/site-reviews").json()}


def test_switch_off_in_settings(client):
    _setting(client.db, {"order": "newest", "showTourReviews": False})
    body = client.get("/site-reviews").json()
    assert [r["id"] for r in body] == ["m1"]
    assert body[0]["author_name"] == "J. Grimaux"  # name still taken from the tours copy


def test_manual_order_keeps_admin_reviews_first(client):
    _setting(client.db, {"order": "manual", "showTourReviews": True})
    body = client.get("/site-reviews").json()
    assert [r["id"] for r in body] == ["m1", "tours-44", "tours-34", "tours-8"]


def test_admin_list_never_includes_tour_testimonials(client):
    client.app.dependency_overrides[get_optional_user] = lambda: object()
    body = client.get("/site-reviews?include_inactive=true").json()
    assert {r["source"] for r in body} == {"manual"}


def test_setting_defaults_and_validation():
    assert site_settings._validate("reviews", {"order": "newest"})["showTourReviews"] is False
    assert site_settings._validate("reviews", {"showTourReviews": True}) == {"order": "newest", "showTourReviews": True}

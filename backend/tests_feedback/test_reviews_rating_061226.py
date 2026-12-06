"""Client tracker 06/12, rows 13 and 15 (trips website Reviews section):

* row 13 — "Display only travel reviews": the Tours testimonials are no longer
  added to the trips list by default (``reviews.showTourReviews``, default
  off; a value saved under the 03/12 key ``includeTourReviews`` is ignored).
* row 15 — "Please display the overall rating (4.9 / 5)": Google is not
  connected, so the box shows the About page "Google reviews box" figures;
  the startup seed creates that box once with the client's 4.9 / 38 and
  never overwrites what the admin entered.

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

from backend.we_travel_service import seed as wt_seed  # noqa: E402
from backend.we_travel_service.app import models, site_settings  # noqa: E402
from backend.we_travel_service.app.db_config import get_db  # noqa: E402
from backend.we_travel_service.app.middleware.auth import get_optional_user, require_staff  # noqa: E402
from backend.we_travel_service.app.routers.v1 import site_reviews  # noqa: E402

CMS_TABLES = [
    models.CmsPage.__table__, models.CmsSection.__table__, models.CmsSectionItem.__table__,
    models.CmsSectionTranslation.__table__, models.CmsSectionItemTranslation.__table__,
    models.CmsForm.__table__, models.CmsFormField.__table__,
]


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.setattr(site_reviews, "fetch_google_reviews", lambda: None)
    monkeypatch.setattr(site_reviews, "fetch_google_summary", lambda: None)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _attach(dbapi_conn, _rec):
        dbapi_conn.execute("ATTACH DATABASE ':memory:' AS we_travel")
        dbapi_conn.execute("ATTACH DATABASE ':memory:' AS tours")

    models.Base.metadata.create_all(engine, tables=[models.SiteReview.__table__, models.SiteSetting.__table__, *CMS_TABLES])
    Session = sessionmaker(bind=engine)
    db = Session()
    db.add(models.SiteReview(id="m1", trip_title="Trip to Japan", month="March", year=2020,
                             content="Nous gardons le souvenir d'un très beau voyage culturel intelligemment organisé.",
                             created_at=datetime(2026, 8, 3, tzinfo=timezone.utc), sort_order=1, is_active=True))
    db.commit()
    db.execute(text(
        "CREATE TABLE tours.reviews (id INTEGER PRIMARY KEY, context_type TEXT NOT NULL, context_location TEXT, "
        "author_name TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT)"
    ))
    db.execute(text("INSERT INTO tours.reviews VALUES (44, 'Architectural Tour Tokyo', NULL, 'Duncan', "
                    "'We had our tour with Roberto and it was great! He was very knowledgeable.', '2026-11-18T12:33:19+00:00')"))
    # Tours copy of the trips review m1: the only place its author name is stored.
    db.execute(text("INSERT INTO tours.reviews VALUES (15, 'Trip', 'Japan (March 2020)', 'M.N. Gillet', "
                    "'Nous gardons le souvenir d''un très beau voyage culturel intelligemment organisé.', '2026-08-07T10:00:00+00:00')"))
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
    # The startup seed opens its own session.
    monkeypatch.setattr(wt_seed, "SessionLocal", Session)
    tc = TestClient(app)
    tc.db = db
    tc.Session = Session
    yield tc
    db.close()
    site_settings._cache.clear()


def _setting(db, value):
    db.add(models.SiteSetting(key="reviews", value_json=json.dumps(value)))
    db.commit()
    site_settings._cache.clear()


def _box(db):
    return (
        db.query(models.CmsSection)
        .join(models.CmsPage, models.CmsPage.id == models.CmsSection.page_id)
        .filter(models.CmsPage.slug == "about", models.CmsSection.section_key == "reviews_summary")
        .all()
    )


# ── Row 13: travel reviews only ────────────────────────────────────────────

def test_default_lists_travel_reviews_only(env):
    body = env.get("/site-reviews").json()
    assert [r["id"] for r in body] == ["m1"]
    assert {r["source"] for r in body} == {"manual"}


def test_travel_reviews_keep_the_author_name_of_their_tours_copy(env):
    # The 2020 Japan reviews have no author in the trips table; the name comes
    # from the tours copy even while the Tours testimonials are not listed.
    body = env.get("/site-reviews").json()
    assert body[0]["author_name"] == "M.N. Gillet"


def test_value_saved_under_the_old_0312_key_is_ignored(env):
    _setting(env.db, {"order": "newest", "includeTourReviews": True})
    assert [r["id"] for r in env.get("/site-reviews").json()] == ["m1"]


def test_admin_can_turn_the_tours_testimonials_back_on(env):
    _setting(env.db, {"order": "newest", "showTourReviews": True})
    body = env.get("/site-reviews").json()
    assert [r["id"] for r in body] == ["tours-44", "m1"]  # the twin (tours-15) is shown once, as m1
    assert body[1]["author_name"] == "M.N. Gillet"


def test_setting_shape():
    assert site_settings.DEFAULTS["reviews"] == {"order": "newest", "showTourReviews": False}
    assert site_settings._validate("reviews", {"includeTourReviews": True}) == {"order": "newest", "showTourReviews": False}
    assert site_settings._validate("reviews", {"showTourReviews": "yes"})["showTourReviews"] is False  # only a real true
    assert site_settings._validate("reviews", {"showTourReviews": True})["showTourReviews"] is True


# ── Row 15: overall rating 4.9 / 5 ─────────────────────────────────────────

def test_without_seed_and_google_no_rating(env):
    summary = env.get("/site-reviews/summary").json()
    assert summary["source"] == "none" and summary["rating"] is None


def test_seed_creates_the_google_box_with_the_clients_figures(env):
    wt_seed.seed_cms_pages()
    box = _box(env.Session())
    assert len(box) == 1 and box[0].title == "4.9" and box[0].subtitle == "38" and not box[0].body
    summary = env.get("/site-reviews/summary").json()
    assert summary == {"rating": 4.9, "total": 38,
                       "url": "https://www.google.com/maps/search/?api=1&query=Artchitectours",
                       "source": "manual", "api": None}


def test_seed_is_idempotent_and_never_overwrites_the_admin(env):
    wt_seed.seed_cms_pages()
    s = env.Session()
    box = _box(s)[0]
    box.title, box.subtitle, box.body = "4.8", "41", "https://g.page/r/example/review"
    s.commit()
    wt_seed.seed_cms_pages()  # next restart
    s2 = env.Session()
    box = _box(s2)
    assert len(box) == 1 and (box[0].title, box[0].subtitle) == ("4.8", "41")
    summary = env.get("/site-reviews/summary").json()
    assert (summary["rating"], summary["total"], summary["url"]) == (4.8, 41, "https://g.page/r/example/review")


def test_admin_clearing_the_box_is_respected(env):
    wt_seed.seed_cms_pages()
    s = env.Session()
    box = _box(s)[0]
    box.title, box.subtitle = "", ""
    s.commit()
    wt_seed.seed_cms_pages()
    assert env.get("/site-reviews/summary").json()["source"] == "none"


def test_live_google_figures_win_over_the_manual_box(env, monkeypatch):
    wt_seed.seed_cms_pages()
    monkeypatch.setattr(site_reviews, "fetch_google_summary",
                        lambda: {"rating": 4.9, "total": 39, "url": "https://maps.google.com/?cid=1", "api": "business_profile"})
    summary = env.get("/site-reviews/summary").json()
    assert (summary["source"], summary["total"], summary["api"]) == ("google", 39, "business_profile")

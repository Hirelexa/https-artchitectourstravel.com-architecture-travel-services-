"""SEO Management Phase 3 — landing page content blocks and trip / tour mapping.

    python -m pytest backend/tests_feedback/test_seo_phase3.py -q
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from backend.we_travel_service.app import (  # noqa: E402
    models, next_departures, seo_blocks, seo_landing, seo_media, seo_pages,
)
from backend.we_travel_service.app.db_config import get_db  # noqa: E402
from backend.we_travel_service.app.middleware import auth  # noqa: E402
from backend.we_travel_service.app.routers.v1 import seo as seo_router  # noqa: E402

TABLES = [models.SeoPage, models.SiteSetting, models.Destination, models.Trip, models.Tour, models.MediaAsset, models.SeoLandingPage, models.SeoLandingLocale, models.SeoRedirect, models.SiteReview, models.TripReview, models.User, models.SeoAuditLog, models.SeoLandingVersion, models.SeoPerformanceMetric, models.SeoRole, models.SeoUserRole]
HERO = "https://cdn.example.com/uploads/hero.jpg"


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool) \
        .execution_options(schema_translate_map={"we_travel": None})
    models.Base.metadata.create_all(engine, tables=[m.__table__ for m in TABLES])
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


@pytest.fixture()
def client(db):
    app = FastAPI()
    app.include_router(seo_router.public_router, prefix="/public/seo")
    app.include_router(seo_router.admin_router, prefix="/admin/seo")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[auth.require_staff] = lambda: SimpleNamespace(id="u1", role="admin")
    return TestClient(app)


def _dest(db, name, country, dtype="both"):
    d = models.Destination(name=name, country=country, slug=seo_landing.slugify(name), destination_type=dtype)
    db.add(d)
    db.commit()
    return d


def _trip(db, slug, dest, trip_type=None, status="UPCOMING", lead=90, departures=(), offered=None):
    meta = {"bookingPolicy": {"leadDays": lead}}
    if trip_type:
        meta["tripType"] = trip_type
    if offered:
        meta["tripOffered"] = offered
    t = models.Trip(title=slug.replace("-", " ").title(), slug=slug, destination_id=dest.id, status=status,
                    trip_metadata=json.dumps(meta))
    db.add(t)
    db.flush()
    for days, slots, tstatus in departures:
        day = datetime.combine(next_departures.company_today() + timedelta(days=days), datetime.min.time(), timezone.utc)
        db.add(models.Tour(trip_id=t.id, departure_date=day, return_date=day + timedelta(days=5),
                           status=tstatus, available_slots=slots, booked_slots=0))
    db.commit()
    return t


def _publishable(db, lp, locale="en"):
    seo_landing.update(db, lp.id, {"hero_image": HERO, "locales": {locale: {
        "h1": f"Architecture in {lp.country} {lp.id[:4]}", "intro": "<p>Short, original.</p>", "status": "published"}}})
    path = {l.locale: l for l in lp.locales}[locale].path
    seo_pages.upsert(db, lp.site, path, locale, {"title": "T" * 40, "description": "D" * 120})
    seo_media.save_texts(db, HERO, {"alt": {locale: "Hero alt"}})


# ─────────────────────────────────────────────────────────── block lists

def test_default_blocks_and_types_per_site_and_page():
    tours_city = [b["type"] for b in seo_blocks.default_blocks("tours", "city")]
    assert tours_city[:3] == ["breadcrumbs", "hero", "intro"] and "city_section" in tours_city
    assert "upcoming_trips" in tours_city and "related_articles" in tours_city
    trips_city = [b["type"] for b in seo_blocks.default_blocks("trips", "city")]
    assert "city_section" not in trips_city and trips_city[-1] == "enquiry_cta"
    assert seo_blocks.default_blocks("trips", "country")[3]["type"] == "related_destinations"
    trips_types = {t["type"] for t in seo_blocks.available_types("trips", "city")}
    assert "city_section" not in trips_types and "related_articles" not in trips_types
    assert "city_section" in {t["type"] for t in seo_blocks.available_types("tours", "city")}
    assert "city_section" not in {t["type"] for t in seo_blocks.available_types("tours", "country")}


def test_block_list_validation(db):
    lp = seo_landing.create(db, "trips", "city", _dest(db, "Lima", "Peru").id)
    clean = seo_blocks.clean_blocks(lp, [
        {"id": "a", "type": "hero"}, {"id": "a", "type": "faq", "heading_level": 3, "layout": "wide"},
        {"type": "featured_tours", "binding": {"limit": 99}}, {"type": "rich_text", "binding": {"variant": "best_time"}}])
    assert clean[0]["id"] == "a" and clean[1]["id"] != "a"  # duplicate id replaced
    assert clean[1]["heading_level"] == 3 and clean[2]["binding"] == {"limit": 24}
    assert clean[3]["binding"] == {"variant": "best_time"}
    for raw, message in [([{"type": "city_section", "binding": {"section": "unique"}}], "not available"),
                         ([{"type": "nope"}], "not available"), ([{"type": "faq", "heading_level": 1}], "H2 or H3"),
                         ([{"type": "faq", "layout": "zigzag"}], "layout"),
                         ([{"type": "rich_text", "binding": {"variant": "x"}}], "kind")]:
        with pytest.raises(seo_blocks.BlockError, match=message):
            seo_blocks.clean_blocks(lp, raw)
    tours = seo_landing.create(db, "tours", "city", _dest(db, "Porto", "Portugal").id)
    with pytest.raises(seo_blocks.BlockError, match="section"):
        seo_blocks.clean_blocks(tours, [{"type": "city_section", "binding": {"section": "hero"}}])
    assert seo_blocks.clean_blocks(lp, None) is None  # back to the default list


def test_block_texts_are_cleaned_per_language(db):
    lp = seo_landing.create(db, "trips", "city", _dest(db, "Lima", "Peru").id)
    blocks = [{"id": "t", "type": "rich_text"}, {"id": "g", "type": "gallery"}, {"id": "v", "type": "video"},
              {"id": "c", "type": "enquiry_cta"}]
    out = seo_blocks.clean_content(blocks, {
        "t": {"title": " Heritage ", "body": "<p>Old <script>alert(1)</script><b>town</b></p>", "evil": "x"},
        "g": {"items": [{"image": "https://cdn.example.com/uploads/a.jpg", "title": "A"}, {"title": ""}]},
        "c": {"cta_label": "Plan it", "cta_url": "/make-your-own-trip"},
        "gone": {"title": "removed block"}})
    assert out["t"] == {"title": "Heritage", "body": "<p>Old <b>town</b></p>"}
    assert out["g"] == {"items": [{"image": "https://cdn.example.com/uploads/a.jpg", "title": "A"}]}
    assert "gone" not in out and out["c"]["cta_url"] == "/make-your-own-trip"
    for raw, message in [({"v": {"video_url": "https://evil.example/x"}}, "YouTube"),
                         ({"g": {"items": [{"image": "https://cdn.example.com/doc.pdf"}]}}, "image"),
                         ({"c": {"cta_url": "javascript:alert(1)"}}, "valid address")]:
        with pytest.raises(seo_blocks.BlockError, match=message):
            seo_blocks.clean_content(blocks, raw)


# ─────────────────────────────────────────────────────────── publish rules

def test_mandatory_blocks_and_content_per_published_language(db):
    lp = seo_landing.create(db, "trips", "city", _dest(db, "Lima", "Peru").id)
    _publishable(db, lp)
    assert seo_landing.validate(db, lp)["errors"] == []  # default blocks: the CTA needs no texts
    seo_landing.update(db, lp.id, {"blocks": [{"id": "h", "type": "hero"}, {"id": "i", "type": "intro"},
                                              {"id": "f", "type": "faq"}, {"id": "b", "type": "breadcrumbs", "visible": False}]})
    errors = seo_landing.validate(db, lp)["errors"]
    assert any("breadcrumbs block is required" in e for e in errors)
    assert any("[en] The block 'FAQ' has no content" in e for e in errors)
    img = "https://cdn.example.com/uploads/landmark.jpg"
    seo_landing.update(db, lp.id, {"blocks": [{"id": "h", "type": "hero"}, {"id": "i", "type": "intro"},
                                              {"id": "b", "type": "breadcrumbs"}, {"id": "l", "type": "landmarks"}],
                                   "locales": {"en": {"blocks": {"l": {"items": [{"title": "Larco museum", "image": img}]}}}}})
    assert any("has no alt text" in e for e in seo_landing.validate(db, lp)["errors"])
    seo_media.save_texts(db, img, {"alt": {"en": "Larco museum courtyard"}})
    assert seo_landing.validate(db, lp)["errors"] == []
    lp, _ = seo_landing.set_status(db, lp.id, "published")
    assert lp.status == "published"


def test_score_rewards_original_text_not_length(db):
    a = seo_landing.create(db, "trips", "city", _dest(db, "Lima", "Peru").id)
    b = seo_landing.create(db, "trips", "city", _dest(db, "Cusco", "Peru").id)
    seo_landing.update(db, a.id, {"locales": {"en": {"intro": "<p>Short but ours.</p>"}}})
    item = lambda lp: next(i for i in seo_landing.score(db, lp)["items"] if i["key"] == "original_content")  # noqa: E731
    assert item(a)["ok"] is True and "300" not in item(a)["label"]
    seo_landing.update(db, b.id, {"blocks": [*seo_blocks.default_blocks("trips", "city"), {"id": "t", "type": "rich_text"}],
                                  "locales": {"en": {"intro": "<p>Cusco text.</p>",
                                                     "blocks": {"t": {"body": "<p>Short but ours.</p>"}}}}})
    assert item(b)["ok"] is False  # one of its texts is copied from Lima's page


# ─────────────────────────────────────────────────────────── mapping

def test_mapping_pins_first_and_excludes(db):
    lima = _dest(db, "Lima", "Peru")
    other = _dest(db, "Cusco", "Peru")
    for slug in ("a-trip", "b-trip", "c-trip"):
        _trip(db, slug, lima, trip_type="trip")
    _trip(db, "pinned-elsewhere", other, trip_type="trip")
    _trip(db, "a-tour", lima, trip_type="tour")
    _trip(db, "draft-trip", other, trip_type="trip", status="DRAFT")
    lp = seo_landing.create(db, "trips", "city", lima.id)
    assert sorted(seo_landing.mapped_trip_slugs(db, lp)) == ["a-trip", "b-trip", "c-trip"]
    seo_landing.update(db, lp.id, {"mapping": {"pinned": ["pinned-elsewhere", "c-trip", "draft-trip"],
                                               "excluded": ["b-trip"]}})
    assert seo_landing.mapped_trip_slugs(db, lp) == ["pinned-elsewhere", "c-trip", "a-trip"]  # draft never shown
    assert sorted(seo_landing.auto_trip_slugs(db, lp)) == ["a-trip", "b-trip", "c-trip"]  # the mapping is kept aside
    assert seo_landing._get(db, lp.id).mapping["excluded"] == ["b-trip"]
    with pytest.raises(seo_blocks.BlockError, match="not a trip"):
        seo_landing.update(db, lp.id, {"mapping": {"pinned": ["a-tour"]}})
    with pytest.raises(seo_blocks.BlockError, match="same time"):
        seo_landing.update(db, lp.id, {"mapping": {"pinned": ["a-trip"], "excluded": ["a-trip"]}})
    seo_landing.update(db, lp.id, {"mapping": {"pinned": [], "excluded": []}})
    assert seo_landing._get(db, lp.id).mapping is None


# ─────────────────────────────────────────────────────────── data blocks

def test_upcoming_trips_only_open_bookable_departures(db):
    lima = _dest(db, "Lima", "Peru")
    _trip(db, "open-trip", lima, departures=[(120, 10, "scheduled"),   # bookable
                                             (60, 10, "scheduled"),    # closed: under 90 days
                                             (150, 0, "scheduled"),    # full
                                             (170, 5, "cancelled")])   # cancelled
    _trip(db, "short-lead", lima, lead=30, departures=[(45, 4, "confirmed")])
    _trip(db, "city-tour", lima, trip_type="tour", departures=[(200, 5, "scheduled")])
    _trip(db, "catalogue", lima, offered="catalogue", departures=[(220, 5, "scheduled")])
    lp = seo_landing.create(db, "tours", "city", lima.id)  # also on the Tours site: the Trips-site trips
    deps = seo_blocks.upcoming_departures(db, lp, 10)
    assert [(d["trip_slug"], d["available_slots"]) for d in deps] == [("short-lead", 4), ("open-trip", 10)]
    assert deps[1]["booking_closes_on"] == (next_departures.company_today() + timedelta(days=30)).isoformat()
    assert len(seo_blocks.upcoming_departures(db, lp, 1)) == 1


def test_testimonials_are_verified_reviews_only(db):
    lima = _dest(db, "Lima", "Peru")
    trip = _trip(db, "peru-trip", lima, trip_type="trip")
    db.add_all([
        models.SiteReview(trip_title="Peru architecture trip", month="May", year=2026, content="Superb guides in Lima.",
                          author_name="A. Ruiz", trip_slug="peru-trip"),
        models.SiteReview(trip_title="Peru", month="May", year=2026, content="Hidden review", is_active=False,
                          trip_slug="peru-trip"),
        models.SiteReview(trip_title="Paris walk", month="May", year=2026, content="About Paris"),
        models.TripReview(trip_id=trip.id, rating=5, body="Booked traveller review", booking_id="bk1"),
        models.TripReview(trip_id=trip.id, rating=1, body="No booking behind it"),
    ])
    db.commit()
    lp = seo_landing.create(db, "trips", "city", lima.id)
    got = seo_blocks.testimonials(db, lp, ["peru-trip"], 10)
    assert [r["body"] for r in got] == ["Superb guides in Lima.", "Booked traveller review"]
    assert got[0]["author"] == "A. Ruiz" and got[1]["rating"] == 5


def test_nearby_destinations_and_public_payload(client, db):
    lima, cusco, quito = _dest(db, "Lima", "Peru"), _dest(db, "Cusco", "Peru"), _dest(db, "Quito", "Ecuador")
    for slug in ("one", "two", "three"):
        _trip(db, slug, lima, trip_type="trip")
    pages = {}
    for d in (lima, cusco, quito):
        lp = seo_landing.create(db, "trips", "city", d.id)
        _publishable(db, lp)
        seo_landing.set_status(db, lp.id, "published")
        pages[d.name] = lp
    country = seo_landing.create(db, "trips", "country", country="Peru")
    _publishable(db, country)
    seo_landing.set_status(db, country.id, "published")
    lima_lp = pages["Lima"]
    seo_landing.update(db, lima_lp.id, {
        "mapping": {"pinned": ["three"]},
        "blocks": [{"id": "b", "type": "breadcrumbs"}, {"id": "h", "type": "hero"}, {"id": "i", "type": "intro"},
                   {"id": "f", "type": "featured_tours", "binding": {"limit": 2}},
                   {"id": "q", "type": "faq", "heading_level": 3}, {"id": "x", "type": "rich_text", "visible": False},
                   {"id": "n", "type": "related_destinations"}, {"id": "c", "type": "enquiry_cta"}],
        "locales": {"en": {"blocks": {"q": {"title": "FAQ", "items": [{"title": "When?", "body": "<p>May</p>"}]},
                                      "x": {"title": "Hidden"}}}}})
    page = client.get("/public/seo/landing", params={"site": "trips", "locale": "en",
                                                     "path": lima_lp.locales[0].path}).json()
    blocks = {b["id"]: b for b in page["blocks"]}
    assert [b["type"] for b in page["blocks"]] == ["breadcrumbs", "hero", "intro", "featured_tours", "faq",
                                                   "related_destinations", "enquiry_cta"]
    assert blocks["f"]["slugs"] == ["three", "one"] and blocks["q"]["heading_level"] == 3
    assert blocks["q"]["items"][0] == {"title": "When?", "body": "<p>May</p>"}
    assert [p["name"] for p in blocks["n"]["pages"]] == ["Cusco", "Quito"]  # same country first
    assert "x" not in blocks and "cta_label" not in blocks["c"]  # hidden; built-in CTA
    peru = client.get("/public/seo/landing", params={"site": "trips", "locale": "en", "path": "/destinations/peru"}).json()
    nearby = next(b for b in peru["blocks"] if b["type"] == "related_destinations")
    assert [p["name"] for p in nearby["pages"]] == ["Cusco", "Lima"]  # a country lists its own cities only
    listed = client.get("/public/seo/landing/list", params={"site": "trips", "locale": "en"}).json()["items"]
    assert listed and all("blocks" not in p and "trip_slugs" not in p for p in listed)


def test_translation_copies_blocks_and_keeps_media(db, monkeypatch):
    from backend.we_travel_service.app import cms_json_translation

    monkeypatch.setattr(cms_json_translation, "translate_cms_text", lambda text, lang: f"[{lang}] {text}")
    lp = seo_landing.create(db, "tours", "city", _dest(db, "Porto", "Portugal").id)
    img = "https://cdn.example.com/uploads/ribeira.jpg"
    seo_landing.update(db, lp.id, {"blocks": [*seo_blocks.default_blocks("tours", "city"), {"id": "l", "type": "landmarks"}],
                                   "locales": {"en": {"intro": "<p>Hello</p>", "blocks": {"l": {
                                       "title": "Landmarks", "items": [{"title": "Ribeira", "image": img}]}}}}})
    row = seo_landing.translate_locale(db, lp.id, "pt")
    assert row.blocks == {"l": {"title": "[PORT] Landmarks", "items": [{"title": "[PORT] Ribeira", "image": img}]}}


def test_admin_round_trip_and_block_types(client, db):
    lima = _dest(db, "Lima", "Peru")
    _trip(db, "one", lima, trip_type="trip")
    lid = client.post("/admin/seo/landing", json={"site": "trips", "page_type": "city", "destination_id": lima.id}).json()["id"]
    got = client.get(f"/admin/seo/landing/{lid}").json()
    assert got["blocks_default"] is True and got["blocks"][0]["type"] == "breadcrumbs"
    assert {"rich_text", "faq", "upcoming_trips"} <= {t["type"] for t in got["block_types"]}
    assert got["auto_trips"] == ["one"] and got["mapping"] == {"pinned": [], "excluded": []}
    res = client.patch(f"/admin/seo/landing/{lid}", json={
        "blocks": [*got["blocks"], {"id": "t", "type": "rich_text", "binding": {"variant": "heritage"}}],
        "locales": {"en": {"blocks": {"t": {"title": "Heritage", "body": "<p>Colonial core</p>"}}}}})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["blocks_default"] is False and body["blocks"][-1]["binding"] == {"variant": "heritage"}
    assert body["locales"]["en"]["blocks"]["t"]["title"] == "Heritage"
    assert client.patch(f"/admin/seo/landing/{lid}", json={"blocks": [{"type": "city_section"}]}).status_code == 422
    assert client.patch(f"/admin/seo/landing/{lid}", json={"mapping": {"pinned": ["nope"]}}).status_code == 422

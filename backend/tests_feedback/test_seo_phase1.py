"""SEO Management Phase 1 — per-page metadata (app/seo_pages.py, routers/v1/seo.py).

    python -m pytest backend/tests_feedback/test_seo_phase1.py -q
"""
import json
import os
import sys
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

from backend.we_travel_service.app import models, seo_pages  # noqa: E402
from backend.we_travel_service.app.db_config import get_db  # noqa: E402
from backend.we_travel_service.app.middleware import auth  # noqa: E402
from backend.we_travel_service.app.routers.v1 import seo as seo_router  # noqa: E402

TABLES = [models.SeoPage, models.SiteSetting, models.CmsPage, models.CmsSection, models.CmsSectionItem, models.CmsSectionTranslation, models.CmsSectionItemTranslation, models.SeoLandingPage, models.SeoLandingLocale, models.SeoAuditLog, models.SeoLandingVersion, models.SeoPerformanceMetric, models.SeoRole, models.SeoUserRole, models.User]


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


@pytest.mark.parametrize("raw,expected", [
    ("/Trips/?x=1#a", "/trips"), ("trips", "/trips"), ("/", "/"), ("", "/"),
    ("https://example.com/Destinations/Spain/Barcelona/", "/destinations/spain/barcelona"),
    ("/caf%C3%A9", "/café"), ("//trips//peru", "/trips/peru"),
])
def test_paths_are_normalised_like_the_websites(raw, expected):
    assert seo_pages.normalise_path(raw) == expected


def test_one_row_per_site_path_and_language(db):
    seo_pages.upsert(db, "trips", "/Trips/Peru/", "en", {"title": "Peru architecture trip — 9 days with architects"})
    seo_pages.upsert(db, "trips", "/trips/peru", "en", {"description": "x" * 100})
    seo_pages.upsert(db, "trips", "/trips/peru", "es", {"title": "Viaje de arquitectura a Perú con arquitectos"})
    seo_pages.upsert(db, "tours", "/trips/peru", "en", {"title": "Same path, other site"})
    assert db.query(models.SeoPage).count() == 3
    en = seo_pages.get_rows(db, "trips", "/trips/peru")["en"]
    assert en.title.startswith("Peru") and en.description == "x" * 100  # second save kept the title


@pytest.mark.parametrize("data,message", [
    ({"canonical_url": "/trips/peru"}, "full address"),
    ({"canonical_url": "htp://x"}, "full address"),
    ({"twitter_card": "big"}, "Social card"),
    ({"schema_types": ["Product"]}, "schema type"),
    ({"status": "live"}, "status"),
    ({"robots_index": False, "sitemap_include": True}, "noindex"),
    ({"og_image": "javascript:alert(1)"}, "social image"),
])
def test_blocking_errors(db, data, message):
    with pytest.raises(seo_pages.SeoValidationError, match=message):
        seo_pages.upsert(db, "trips", "/x", "en", data)


def test_length_advisories_do_not_block(db):
    _, warnings = seo_pages.upsert(db, "trips", "/x", "en", {"title": "Short", "description": "Too short"})
    assert len(warnings) == 2 and "Meta title is 5 characters" in warnings[0]


def test_unknown_site_or_language_is_refused(db):
    with pytest.raises(seo_pages.SeoValidationError):
        seo_pages.upsert(db, "blog", "/x", "en", {})
    with pytest.raises(seo_pages.SeoValidationError):
        seo_pages.upsert(db, "trips", "/x", "de", {})
    row, _ = seo_pages.upsert(db, "tours", "/x", "CAT", {"title": "Ok"})  # CMS codes accepted
    assert row.locale == "ca"


def test_public_endpoint_returns_published_rows_without_keywords(client, db):
    seo_pages.upsert(db, "trips", "/trips", "en", {
        "title": "Architecture trips guided by architects", "keyword_primary": "architecture trips",
        "keywords_secondary": "study trip, biennale", "robots_follow": False, "twitter_card": "summary"})
    seo_pages.upsert(db, "trips", "/draft", "en", {"title": "Draft page", "status": "draft"})
    seo_pages.upsert(db, "trips", "/trips", "es", {"title": "Viajes de arquitectura"})
    body = client.get("/public/seo/pages", params={"site": "trips", "locale": "en"}).json()
    assert set(body["pages"]) == {"/trips"}
    page = body["pages"]["/trips"]
    assert page["title"] == "Architecture trips guided by architects"
    assert page["robotsFollow"] is False and page["twitterCard"] == "summary"
    assert not any("keyword" in k.lower() for k in page)
    assert body["robots"] == {"extra": ""}


def test_admin_round_trip_and_warnings(client):
    res = client.put("/admin/seo/pages", json={
        "site": "tours", "path": "/Destinations/Barcelona", "locale": "es",
        "title": "Tours de arquitectura en Barcelona con arquitectos locales",
        "canonical_url": "https://www.artchitectours.es/destinos/espana/barcelona"})
    assert res.status_code == 200, res.text
    assert res.json()["page"]["path"] == "/destinations/barcelona" and res.json()["warnings"] == []
    got = client.get("/admin/seo/pages", params={"site": "tours", "path": "/destinations/barcelona"}).json()
    assert got["locales"]["es"]["canonical_url"].startswith("https://") and got["locales"]["en"] is None
    bad = client.put("/admin/seo/pages", json={"site": "tours", "path": "/x", "locale": "en", "canonical_url": "x"})
    assert bad.status_code == 422
    assert client.delete("/admin/seo/pages", params={"site": "tours", "path": "/destinations/barcelona"}).json() == {"deleted": 1}


def test_admin_requires_a_staff_login(db):
    app = FastAPI()
    app.include_router(seo_router.admin_router, prefix="/admin/seo")
    app.dependency_overrides[get_db] = lambda: db
    assert TestClient(app).get("/admin/seo/settings").status_code in (401, 403)


def test_robots_settings_are_validated(client):
    ok = client.put("/admin/seo/settings", json={"trips": {"robotsExtra": "# private\nDisallow: /book/\nUser-agent: GPTBot\nDisallow: /"}})
    assert ok.status_code == 200 and "Disallow: /book/" in ok.json()["trips"]["robotsExtra"]
    assert client.get("/public/seo/pages", params={"site": "trips", "locale": "en"}).json()["robots"]["extra"].startswith("# private")
    bad = client.put("/admin/seo/settings", json={"tours": {"robotsExtra": "<script>"}})
    assert bad.status_code == 422


def _cms_seo(db, path, eng, esp=None, noindex=False):
    page = db.query(models.CmsPage).filter_by(slug="seo").first()
    if page is None:
        page = models.CmsPage(slug="seo", title="SEO")
        db.add(page)
        db.flush()
    sec = models.CmsSection(page_id=page.id, section_key=f"path:{path}", title=eng.get("title"),
                            subtitle=eng.get("subtitle"), body=eng.get("body"), image_url=eng.get("image_url"),
                            media_json=json.dumps({"noindex": noindex}))
    db.add(sec)
    db.flush()
    db.add(models.CmsSectionTranslation(section_id=sec.id, language="ENG", **eng))
    if esp:
        db.add(models.CmsSectionTranslation(section_id=sec.id, language="ESP", **esp))
    db.commit()


def test_legacy_entries_are_imported_once_and_can_be_rolled_back(db):
    _cms_seo(db, "/trips", {"title": "Trips — Artchitectours", "subtitle": "All trips", "body": "trips, architecture",
                            "image_url": "https://cdn.example/og.jpg"},
             {"title": "Viajes — Artchitectours", "subtitle": "Todos los viajes"})
    _cms_seo(db, "/pages/private", {"title": "Private"}, noindex=True)
    seo_pages.upsert(db, "trips", "/trips", "es", {"title": "Edited in the new module"})
    stats = seo_pages.import_legacy(db)
    assert stats == {"imported": 2, "kept": 1, "skipped": False}
    en = seo_pages.get_rows(db, "trips", "/trips")["en"]
    assert (en.title, en.description, en.og_image, en.source) == ("Trips — Artchitectours", "All trips", "https://cdn.example/og.jpg", "legacy")
    assert en.keywords_secondary == ["trips", "architecture"]
    assert seo_pages.get_rows(db, "trips", "/trips")["es"].title == "Edited in the new module"  # never overwritten
    assert seo_pages.get_rows(db, "trips", "/pages/private")["en"].robots_index is False
    assert seo_pages.import_legacy(db)["skipped"] is True
    assert seo_pages.rollback_legacy(db) == 2
    assert db.query(models.SeoPage).count() == 1  # the admin edit stays
    assert seo_pages.import_legacy(db)["imported"] == 2  # can run again after a rollback


def test_tours_city_seo_sections_are_imported():
    from backend.tours_service.app import models as tm

    from sqlalchemy import event

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool) \
        .execution_options(schema_translate_map={"we_travel": None})
    # Both services have a cms_pages table: the tours schema is its own database.
    event.listen(engine, "connect", lambda conn, _rec: conn.execute("ATTACH DATABASE ':memory:' AS tours"))
    models.Base.metadata.create_all(engine, tables=[m.__table__ for m in TABLES])
    tm.Base.metadata.create_all(engine, tables=[tm.CmsPage.__table__, tm.CmsSection.__table__, tm.CmsSectionTranslation.__table__])
    db = sessionmaker(bind=engine)()
    page = tm.CmsPage(slug="destination-barcelona", title="Barcelona")
    db.add(page)
    db.flush()
    sec = tm.CmsSection(page_id=page.id, section_key="seo", title="Barcelona architecture tours",
                        subtitle="Guided by local architects", body="barcelona architecture tour")
    db.add(sec)
    db.flush()
    db.add(tm.CmsSectionTranslation(section_id=sec.id, language="CAT", title="Tours d'arquitectura a Barcelona"))
    db.commit()
    assert seo_pages.import_legacy(db)["imported"] == 2
    rows = seo_pages.get_rows(db, "tours", "/destinations/barcelona")
    assert rows["en"].description == "Guided by local architects" and rows["en"].page_type == "city"
    assert rows["ca"].title == "Tours d'arquitectura a Barcelona"
    assert rows["en"].keywords_secondary == ["barcelona architecture tour"]


def test_translate_returns_machine_translation_for_review_only(client, db, monkeypatch):
    from backend.we_travel_service.app import cms_json_translation as cjt

    monkeypatch.setattr(cjt, "_default_translate", lambda text, lang: f"[{lang}] {text}")
    res = client.post("/admin/seo/translate", json={"locale": "pt", "fields": {
        "title": "Barcelona architecture tours", "canonical_url": "https://x.example/a", "description": ""}})
    assert res.json() == {"locale": "pt", "fields": {"title": "[PORT] Barcelona architecture tours"}}
    assert db.query(models.SeoPage).count() == 0  # nothing saved
    assert client.post("/admin/seo/translate", json={"locale": "en", "fields": {"title": "x"}}).json()["fields"] == {}

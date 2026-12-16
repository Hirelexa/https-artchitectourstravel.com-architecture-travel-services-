"""SEO Management Phase 2 — landing pages, redirects, image texts, overview.

    python -m pytest backend/tests_feedback/test_seo_phase2.py -q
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

from backend.we_travel_service.app import (  # noqa: E402
    models, seo_landing, seo_media, seo_overview, seo_pages, seo_redirects, url_redirects,
)
from backend.we_travel_service.app.db_config import get_db  # noqa: E402
from backend.we_travel_service.app.middleware import auth  # noqa: E402
from backend.we_travel_service.app.routers.v1 import seo as seo_router  # noqa: E402

TABLES = [models.SeoPage, models.SiteSetting, models.CmsPage, models.CmsSection, models.CmsSectionItem, models.CmsSectionTranslation, models.CmsSectionItemTranslation, models.Destination, models.Trip, models.MediaAsset, models.SeoLandingPage, models.SeoLandingLocale, models.SeoRedirect, models.Tour, models.SeoAuditLog, models.SeoLandingVersion, models.SeoPerformanceMetric, models.SeoRole, models.SeoUserRole, models.User]
INTRO = ("Barcelona is a laboratory of architecture: Gothic quarters, Gaudí's modernisme, Cerdà's grid and "
         "the contemporary waterfront. Our architects walk you through the city's layers, from the medieval "
         "Born to the Olympic Village and the new Glòries district, explaining how each era answered the "
         "questions of its time. ")


@pytest.fixture()
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool) \
        .execution_options(schema_translate_map={"we_travel": None})
    models.Base.metadata.create_all(engine, tables=[m.__table__ for m in TABLES])
    session = sessionmaker(bind=engine)()
    # No website to read a sitemap from: the overview uses the database.
    monkeypatch.setattr(seo_overview, "_sitemap_paths", lambda site: None)
    seo_overview.clear_cache()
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


def _dest(db, name, country, slug=None, dtype="both", **kw):
    d = models.Destination(name=name, country=country, slug=slug or seo_landing.slugify(name),
                           destination_type=dtype, **kw)
    db.add(d)
    db.commit()
    return d


def _trip(db, title, slug, dest, status="UPCOMING", trip_type=None):
    meta = json.dumps({"tripType": trip_type}) if trip_type else None
    t = models.Trip(title=title, slug=slug, destination_id=dest.id, status=status, trip_metadata=meta)
    db.add(t)
    db.commit()
    return t


def _ready(db, lp, locale="en", path=None, h1=None, intro=INTRO, alt="Barcelona waterfront"):
    """Fill everything publishing needs for one language."""
    loc = {l.locale: l for l in lp.locales}.get(locale)
    path = path or (loc.path if loc else lp.locales[0].path)
    seo_landing.update(db, lp.id, {"hero_image": "https://cdn.example.com/uploads/bcn.jpg",
                                   "locales": {locale: {"h1": h1 or f"Architecture in Barcelona ({locale})",
                                                        "intro": intro, "status": "published"}}})
    path = {l.locale: l for l in lp.locales}[locale].path
    seo_pages.upsert(db, lp.site, path, locale, {"title": "Barcelona architecture tours with architects",
                                                 "description": "d" * 140})
    seo_media.save_texts(db, "https://cdn.example.com/uploads/bcn.jpg", {"alt": {locale: alt}})


# ─────────────────────────────────────────────────────────── redirects

def test_redirect_loops_are_refused(db):
    seo_redirects.save(db, "trips", "/a", "/b")
    seo_redirects.save(db, "trips", "/b", "/c")  # /a now points straight to /c
    with pytest.raises(seo_redirects.SeoRedirectError, match="loop"):
        seo_redirects.save(db, "trips", "/c", "/a")
    with pytest.raises(seo_redirects.SeoRedirectError, match="itself"):
        seo_redirects.save(db, "trips", "/x", "/X/")


def test_chains_are_collapsed_both_ways(db):
    seo_redirects.save(db, "trips", "/old", "/mid")
    _, notes = seo_redirects.save(db, "trips", "/mid", "/new")
    rows = {r.source: r.target for r in db.query(models.SeoRedirect)}
    assert rows == {"/old": "/new", "/mid": "/new"} and "/old now points straight to /new." in notes
    row, notes = seo_redirects.save(db, "trips", "/older", "/old")  # target is itself redirected
    assert row.target == "/new" and "now points straight to /new" in notes[0]
    assert seo_redirects.final_target(db, "trips", None, "/older") == ("/new", 1, False)


def test_redirect_validation(db):
    for args, message in [(("blog", "/a", "/b"), "site"), (("trips", "/", "/b"), "home page"),
                          (("trips", "/a", ""), "target"), (("trips", "/a", "/b", 307), "301"),
                          (("trips", "/a", "https://x.com/a b"), "spaces")]:
        with pytest.raises(seo_redirects.SeoRedirectError, match=message):
            seo_redirects.save(db, *args)
    with pytest.raises(seo_redirects.SeoRedirectError, match="language"):
        seo_redirects.save(db, "tours", "/a", "/b", 301, "de")


def test_language_rule_wins_over_all_languages(db):
    seo_redirects.save(db, "tours", "/a", "/all")
    seo_redirects.save(db, "tours", "/a", "/spanish", 302, "es")
    assert seo_redirects.final_target(db, "tours", "es", "/a")[0] == "/spanish"
    assert seo_redirects.final_target(db, "tours", "fr", "/a")[0] == "/all"
    assert len(seo_redirects.public_list(db, "tours")) == 2


def test_trip_slug_changes_are_mirrored_and_cms_list_imported_once(db):
    url_redirects.record_redirect(db, "/trips/old-peru", "/trips/peru")
    assert {(r.source, r.target, r.reason) for r in db.query(models.SeoRedirect)} == {
        ("/trips/old-peru", "/trips/peru", "slug-change")}
    db.query(models.SeoRedirect).delete()
    db.commit()
    assert seo_redirects.import_cms_redirects(db) == {"imported": 1, "skipped": False}
    assert seo_redirects.import_cms_redirects(db)["skipped"] is True
    # A trip now lives at the old path again: both lists drop the redirect.
    url_redirects.drop_redirect_from(db, "/trips/old-peru")
    assert db.query(models.SeoRedirect).count() == 0


def test_redirect_api_round_trip(client):
    res = client.post("/admin/seo/redirects", json={"site": "trips", "source": "/Old-Page/", "target": "/about"})
    assert res.status_code == 201, res.text
    rid = res.json()["redirect"]["id"]
    assert res.json()["redirect"]["source"] == "/old-page"
    res = client.put(f"/admin/seo/redirects/{rid}", json={"site": "trips", "source": "/old-page", "target": "/contact", "code": 302})
    assert res.json()["redirect"]["target"] == "/contact" and res.json()["redirect"]["code"] == 302
    assert client.post("/admin/seo/redirects", json={"site": "trips", "source": "/contact", "target": "/old-page"}).status_code == 422
    pub = client.get("/public/seo/redirects", params={"site": "trips"}).json()["items"]
    assert pub == [{"source": "/old-page", "target": "/contact", "code": 302, "locale": None}]
    assert client.delete(f"/admin/seo/redirects/{rid}").json() == {"deleted": True}


# ─────────────────────────────────────────────────────────── landing pages

def test_create_city_page_with_slugs_from_the_destination(db):
    dest = _dest(db, "Barcelona", "Spain")
    lp = seo_landing.create(db, "trips", "city", dest.id)
    en = lp.locales[0]
    assert (en.locale, en.path, en.status) == ("en", "/destinations/spain/barcelona", "draft")
    assert lp.hero_image is None and lp.schema_types[0] == "WebPage"
    with pytest.raises(seo_landing.LandingConflict):
        seo_landing.create(db, "trips", "city", dest.id)
    seo_landing.create(db, "tours", "city", dest.id)  # the other site may have its own


def test_tours_city_pages_use_the_public_slug(db):
    _dest(db, "Barcelona", "Spain", slug="barcelona", dtype="trips")
    tours_bcn = _dest(db, "Barcelona", "Spain", slug="barcelona-4", dtype="tours")
    lp = seo_landing.create(db, "tours", "city", tours_bcn.id)
    assert lp.locales[0].path == "/destinations/spain/barcelona"
    assert {s for _, s, _ in seo_landing._landing_redirect_sources(db, lp)} == set()  # nothing published yet


def test_slug_uniqueness_and_format(db):
    bcn, gir = _dest(db, "Barcelona", "Spain"), _dest(db, "Girona", "Spain")
    a = seo_landing.create(db, "trips", "city", bcn.id)
    b = seo_landing.create(db, "trips", "city", gir.id)
    with pytest.raises(seo_landing.LandingConflict, match="already used"):
        seo_landing.update(db, b.id, {"locales": {"en": {"city_slug": "barcelona"}}})
    with pytest.raises(seo_landing.LandingError, match="lower-case"):
        seo_landing.update(db, a.id, {"locales": {"en": {"city_slug": "Barça!"}}})
    # Same path in another language is fine (each language has its own URL space).
    seo_landing.update(db, b.id, {"locales": {"es": {"city_slug": "barcelona", "country_slug": "espana"}}})
    with pytest.raises(seo_landing.LandingError, match="language"):
        seo_landing.update(db, a.id, {"locales": {"pt": {"h1": "x"}}})  # Trips: EN / ES / FR only


def test_reserved_paths_are_refused(db):
    _dest(db, "Singapore", "Singapore", dtype="tours")
    lp = seo_landing.create(db, "tours", "country", country="Singapore")
    assert lp.locales[0].path == "/destinations/singapore-country"  # /destinations/singapore is the city
    with pytest.raises(seo_landing.LandingConflict, match="city page"):
        seo_landing.update(db, lp.id, {"locales": {"en": {"country_slug": "singapore"}}})
    _dest(db, "Lima", "America")
    trips_lp = seo_landing.create(db, "trips", "country", country="America")
    assert trips_lp.locales[0].path == "/destinations/america-country"  # region hub of the Trips site


def test_publish_blocks_until_the_page_is_complete(db):
    dest = _dest(db, "Barcelona", "Spain")
    lp = seo_landing.create(db, "trips", "city", dest.id)
    with pytest.raises(seo_landing.LandingError) as exc:
        seo_landing.set_status(db, lp.id, "published")
    assert "No language is marked to publish" in str(exc.value)
    assert "[en] Meta title is missing (SEO tab)." in str(exc.value)  # the rest is listed too
    seo_landing.update(db, lp.id, {"locales": {"en": {"status": "published"}}})
    report = seo_landing.validate(db, lp)
    for needle in ("introduction is missing", "Meta title", "Meta description", "Hero image"):
        assert any(needle in e for e in report["errors"]), needle
    _ready(db, lp)
    assert seo_landing.validate(db, lp)["errors"] == []
    lp, _ = seo_landing.set_status(db, lp.id, "published")
    assert lp.status == "published" and lp.published_at is not None


def test_duplicate_h1_blocks_publishing(db):
    a = seo_landing.create(db, "trips", "city", _dest(db, "Barcelona", "Spain").id)
    b = seo_landing.create(db, "trips", "city", _dest(db, "Girona", "Spain").id)
    _ready(db, a, h1="Architecture trips in Catalonia")
    _ready(db, b, h1="Architecture trips in Catalonia", intro=INTRO + "Girona.")
    assert any("same H1" in e for e in seo_landing.validate(db, b)["errors"])


def test_published_slug_change_moves_metadata_and_redirects(db):
    lp = seo_landing.create(db, "trips", "city", _dest(db, "Barcelona", "Spain").id)
    _ready(db, lp)
    seo_landing.set_status(db, lp.id, "published")
    _, notes = seo_landing.update(db, lp.id, {"locales": {"en": {"city_slug": "barcelona-city"}}})
    assert notes == ["/destinations/spain/barcelona now redirects (301) to /destinations/spain/barcelona-city (en)."]
    assert seo_pages.get_rows(db, "trips", "/destinations/spain/barcelona-city")["en"].title
    assert seo_redirects.final_target(db, "trips", "en", "/destinations/spain/barcelona")[0] == \
        "/destinations/spain/barcelona-city"
    # Going back to the old slug removes the redirect instead of looping.
    seo_landing.update(db, lp.id, {"locales": {"en": {"city_slug": "barcelona"}}})
    assert seo_redirects.final_target(db, "trips", "en", "/destinations/spain/barcelona") == \
        ("/destinations/spain/barcelona", 0, False)


def test_tours_city_publish_redirects_the_flat_url_and_unpublish_restores_it(db):
    _dest(db, "Barcelona", "Spain", slug="barcelona", dtype="trips")
    dest = _dest(db, "Barcelona", "Spain", slug="barcelona-4", dtype="tours")
    lp = seo_landing.create(db, "tours", "city", dest.id)
    _ready(db, lp)
    lp, notes = seo_landing.set_status(db, lp.id, "published")
    pub = {(r["source"], r["target"], r["locale"]) for r in seo_redirects.public_list(db, "tours")}
    assert pub == {("/destinations/barcelona", "/destinations/spain/barcelona", "en"),
                   ("/destinations/barcelona-4", "/destinations/spain/barcelona", "en")}
    seo_landing.set_status(db, lp.id, "draft")
    assert seo_redirects.public_list(db, "tours") == []


def test_public_endpoints_return_published_pages_and_languages_only(client, db):
    dest = _dest(db, "Barcelona", "Spain")
    _trip(db, "Barcelona modernisme", "barcelona-modernisme", dest)
    _trip(db, "Draft trip", "draft-trip", dest, status="DRAFT")
    _trip(db, "City tour", "bcn-tour", dest, trip_type="tour")
    lp = seo_landing.create(db, "trips", "city", dest.id)
    _ready(db, lp)
    seo_landing.update(db, lp.id, {"locales": {"es": {"h1": "Arquitectura en Barcelona", "country_slug": "espana"}}})
    q = {"site": "trips", "locale": "en", "path": "/destinations/spain/barcelona"}
    assert client.get("/public/seo/landing", params=q).status_code == 404  # draft page
    seo_landing.set_status(db, lp.id, "published")
    page = client.get("/public/seo/landing", params=q).json()
    assert page["h1"] == "Architecture in Barcelona (en)" and page["hero_alt"] == "Barcelona waterfront"
    assert page["alternates"] == {"en": "/destinations/spain/barcelona"}  # ES is still a draft
    assert page["trip_slugs"] == ["barcelona-modernisme"]
    assert client.get("/public/seo/landing", params={**q, "locale": "es", "path": "/destinations/espana/barcelona"}).status_code == 404
    # Language switcher: the English path asked in Spanish → that language's own path, once published.
    seo_pages.upsert(db, "trips", "/destinations/espana/barcelona", "es", {"title": "Barcelona", "description": "e" * 130})
    seo_media.save_texts(db, "https://cdn.example.com/uploads/bcn.jpg", {"alt": {"es": "Frente marítimo"}})
    seo_landing.update(db, lp.id, {"locales": {"es": {"intro": INTRO, "status": "published"}}})  # checks pass: goes live
    assert client.get("/public/seo/landing", params={**q, "locale": "es"}).json() == {"redirect": "/destinations/espana/barcelona"}
    assert client.get("/public/seo/landing", params={**q, "locale": "fr"}).status_code == 404
    assert [p["path"] for p in client.get("/public/seo/landing/list", params={"site": "trips", "locale": "en"}).json()["items"]] == \
        ["/destinations/spain/barcelona"]
    assert client.get("/public/seo/landing/list", params={"site": "tours", "locale": "en"}).json()["items"] == []


def test_score_is_internal_and_explained(db):
    dest = _dest(db, "Barcelona", "Spain")
    _trip(db, "Barcelona modernisme", "barcelona-modernisme", dest)
    lp = seo_landing.create(db, "trips", "city", dest.id)
    empty = seo_landing.score(db, lp)
    assert empty["max"] == 100 and empty["total"] == 45  # default H1, trip link, canonical, schema, indexing
    _ready(db, lp)
    full = seo_landing.score(db, lp)
    assert full["total"] == 90  # mobile / performance is measured in Phase 6
    assert {i["key"] for i in full["items"] if not i["ok"]} == {"mobile_performance"}


def test_translate_creates_a_machine_translated_draft(db, monkeypatch):
    from backend.we_travel_service.app import cms_json_translation

    monkeypatch.setattr(cms_json_translation, "translate_cms_text", lambda text, lang: f"[{lang}] {text}")
    lp = seo_landing.create(db, "tours", "city", _dest(db, "Barcelona", "Spain").id)
    seo_landing.update(db, lp.id, {"locales": {"en": {"intro": "Hello"}}})
    row = seo_landing.translate_locale(db, lp.id, "ca")
    assert row.status == "draft" and row.machine_translated and row.intro == "[CAT] Hello"
    # Phase 4: its own slugs, from the translated country / city names.
    assert row.path == "/destinations/cat-spain/cat-barcelona"


def test_landing_api_and_unpublish_before_delete(client, db):
    dest = _dest(db, "Porto", "Portugal")
    opts = client.get("/admin/seo/landing/options").json()
    assert opts["countries"] == ["Portugal"] and opts["cities"][0]["name"] == "Porto"
    res = client.post("/admin/seo/landing", json={"site": "tours", "page_type": "city", "destination_id": dest.id})
    assert res.status_code == 201, res.text
    lid = res.json()["id"]
    assert client.post("/admin/seo/landing", json={"site": "tours", "page_type": "city", "destination_id": dest.id}).status_code == 409
    assert client.post(f"/admin/seo/landing/{lid}/status", json={"status": "published"}).status_code == 422
    res = client.patch(f"/admin/seo/landing/{lid}", json={"locales": {"en": {"h1": "Porto architecture tours"}}})
    assert res.json()["locales"]["en"]["h1"] == "Porto architecture tours" and "validation" in res.json()
    assert client.get("/admin/seo/landing", params={"site": "tours"}).json()["items"][0]["id"] == lid
    assert client.get("/admin/seo/landing/nope").status_code == 404
    assert client.delete(f"/admin/seo/landing/{lid}").json() == {"deleted": True}


# ─────────────────────────────────────────────────────────── image texts / overview

def test_image_texts_are_merged_per_language(client, db):
    url = "https://res.cloudinary.com/demo/image/upload/park-guell.jpg"
    seo_media.save_texts(db, url, {"alt": {"en": "Park Güell terrace", "es": "Terraza del Park Güell"}})
    seo_media.save_texts(db, url.replace("https", "http"), {"alt": {"es": ""}, "caption": {"en": "Gaudí, 1914"}})
    row = seo_media.find(db, url)
    assert row.kind == "image" and row.alt == {"en": "Park Güell terrace"} and row.caption == {"en": "Gaudí, 1914"}
    assert client.put("/admin/seo/media", json={"url": "not an image", "alt": {"en": "x"}}).status_code == 422
    assert client.put("/admin/seo/media", json={"url": url, "alt": {"de": "x"}}).status_code == 422
    assert client.get("/public/seo/media", params={"url": url}).json()["alt"] == {"en": "Park Güell terrace"}


def test_overview_lists_missing_meta_duplicates_alt_and_links(client, db):
    dest = _dest(db, "Barcelona", "Spain", cover_image="https://cdn.example.com/uploads/cover.jpg")
    _trip(db, "Peru", "peru", dest)
    _trip(db, "Gaudí walk", "gaudi-walk", dest, trip_type="tour")  # Tours site only
    _trip(db, "Draft", "draft-trip", dest, status="DRAFT")
    seo_pages.upsert(db, "trips", "/trips/peru", "en", {"title": "Same title", "description": "x" * 120})
    seo_pages.upsert(db, "trips", "/about", "en", {"title": "Same title", "description": "y" * 120})
    page = models.CmsPage(slug="home")
    db.add(page)
    db.flush()
    db.add(models.CmsSection(page_id=page.id, section_key="hero", body='<a href="/trips/gone">x</a> <a href="/old">y</a>'))
    db.commit()
    seo_redirects.save(db, "trips", "/old", "/about")
    body = client.get("/admin/seo/overview", params={"site": "trips", "refresh": True}).json()
    assert body["inventory"]["source"] == "database" and body["inventory"]["locales"] == ["en", "es", "fr"]
    missing = {m["path"]: m["locales"] for m in body["missing_meta"]["items"]}
    assert missing["/trips/peru"] == ["es", "fr"] and missing["/"] == ["en", "es", "fr"]
    assert "/trips/gaudi-walk" not in missing and "/trips/draft-trip" not in missing
    assert body["duplicate_titles"] == [{"locale": "en", "value": "same title", "paths": ["/about", "/trips/peru"]}]
    assert {b["link"] for b in body["broken_links"]} == {"/trips/gone"}
    assert body["redirected_links"][0] == {"link": "/old", "target": "/about", "where": "home › hero"}
    assert client.get("/admin/seo/overview", params={"site": "blog"}).status_code == 422
    tours = {m["path"] for m in client.get("/admin/seo/overview", params={"site": "tours"}).json()["missing_meta"]["items"]}
    # A trip without a type is on both sites; drafts on neither.
    assert {"/tour/gaudi-walk", "/tour/peru", "/destinations/barcelona"} <= tours and "/tour/draft-trip" not in tours


def test_trip_and_tour_seo_lists_the_site_s_own_items(client, db):
    dest = _dest(db, "Lima", "Peru")
    _trip(db, "Peru trip", "peru", dest, trip_type="trip")
    _trip(db, "Lima walk", "lima-walk", dest, trip_type="tour")
    _trip(db, "Both", "both", dest)
    seo_pages.upsert(db, "trips", "/trips/peru", "es", {"title": "Perú", "description": "z" * 120})
    trips = client.get("/admin/seo/trips-tours", params={"site": "trips"}).json()["items"]
    assert [(t["slug"], t["seo_locales"]) for t in trips] == [("both", []), ("peru", ["es"])]
    tours = client.get("/admin/seo/trips-tours", params={"site": "tours"}).json()["items"]
    assert [t["path"] for t in tours] == ["/tour/both", "/tour/lima-walk"]


def test_phase2_admin_endpoints_require_a_staff_login(db):
    app = FastAPI()
    app.include_router(seo_router.admin_router, prefix="/admin/seo")
    app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app)
    for method, url in [("get", "/admin/seo/landing"), ("post", "/admin/seo/landing"), ("get", "/admin/seo/redirects"),
                        ("put", "/admin/seo/media"), ("get", "/admin/seo/overview"), ("get", "/admin/seo/trips-tours")]:
        assert getattr(c, method)(url).status_code in (401, 403), url

"""SEO Management Phases 4–6 — multilingual review, workflow, versions, roles,
previews, live score, dashboard and Google integrations.

    python -m pytest backend/tests_feedback/test_seo_phase456.py -q
"""
import os
import sys
import time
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
    models, seo_access, seo_analytics, seo_history, seo_landing, seo_media, seo_pages,
)
from backend.we_travel_service.app.db_config import get_db  # noqa: E402
from backend.we_travel_service.app.middleware import auth  # noqa: E402
from backend.we_travel_service.app.routers.v1 import seo as seo_router  # noqa: E402

TABLES = [models.User, models.SeoPage, models.SiteSetting, models.Destination, models.Trip, models.Tour,
          models.MediaAsset, models.SeoLandingPage, models.SeoLandingLocale, models.SeoRedirect, models.SeoAuditLog,
          models.SeoLandingVersion, models.SeoPerformanceMetric, models.SeoRole, models.SeoUserRole,
          models.SiteReview, models.TripReview]
HERO = "https://cdn.example.com/uploads/hero.jpg"


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool) \
        .execution_options(schema_translate_map={"we_travel": None})
    models.Base.metadata.create_all(engine, tables=[m.__table__ for m in TABLES])
    session = sessionmaker(bind=engine)()
    seo_access.seed_roles(session)
    yield session
    session.close()


def _user(db, uid, role="staff", seo_role=None):
    u = models.User(id=uid, email=f"{uid}@example.com", full_name=uid.title(), role=role, is_active=True)
    db.add(u)
    db.commit()
    if seo_role:
        seo_access.assign(db, uid, seo_role)
    return u


@pytest.fixture()
def api(db):
    """client.as_(user) → requests signed in as that user."""
    app = FastAPI()
    app.include_router(seo_router.public_router, prefix="/public/seo")
    app.include_router(seo_router.admin_router, prefix="/admin/seo")
    current = {"user": None}
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[auth.require_staff] = lambda: current["user"]
    client = TestClient(app)

    def as_(user):
        current["user"] = user
        return client
    client.as_ = as_
    return client


def _dest(db, name="Lima", country="Peru"):
    d = models.Destination(name=name, country=country, slug=seo_landing.slugify(name), destination_type="both")
    db.add(d)
    db.commit()
    return d


def _ready(db, lp, locale="en", h1="Architecture trips to Lima"):
    seo_landing.update(db, lp.id, {"hero_image": HERO, "locales": {locale: {"h1": h1, "intro": "<p>Ours.</p>",
                                                                            "status": "published"}}})
    path = {l.locale: l for l in seo_landing._get(db, lp.id).locales}[locale].path
    seo_pages.upsert(db, lp.site, path, locale, {"title": "T" * 40, "description": "D" * 120})
    seo_media.save_texts(db, HERO, {"alt": {locale: "Hero alt"}})
    return path


# ─────────────────────────────────────────────────────────── roles (Phase 5)

def test_spec_roles_are_seeded_with_the_permission_matrix(db):
    roles = {r["key"]: set(r["permissions"]) for r in seo_access.list_roles(db)}
    assert roles["content_editor"] == {"create", "edit", "preview"}
    assert roles["seo_manager"] == {"create", "edit", "preview", "approve", "redirects"}
    assert roles["publisher"] == roles["seo_manager"] | {"publish", "rollback"}
    assert roles["super_admin"] == set(seo_access.PERMISSIONS)
    assert seo_access.seed_roles(db) == 0  # idempotent, never overwrites


def test_permissions_are_enforced_by_the_api(api, db):
    master = _user(db, "master", role="admin")
    editor = _user(db, "editor", seo_role="content_editor")
    manager = _user(db, "manager", seo_role="seo_manager")
    publisher = _user(db, "publisher", seo_role="publisher")
    nobody = _user(db, "nobody")
    dest = _dest(db)
    assert api.as_(nobody).get("/admin/seo/landing").status_code == 403
    assert api.as_(editor).get("/admin/seo/me").json()["permissions"] == ["create", "edit", "preview"]
    lid = api.as_(editor).post("/admin/seo/landing", json={"site": "trips", "page_type": "city", "destination_id": dest.id}).json()["id"]
    assert api.as_(editor).patch(f"/admin/seo/landing/{lid}", json={"locales": {"en": {"h1": "Lima"}}}).status_code == 200
    for method, url, body in [("post", f"/admin/seo/landing/{lid}/publish", None), ("post", f"/admin/seo/landing/{lid}/approve", None),
                              ("post", "/admin/seo/redirects", {"site": "trips", "source": "/a", "target": "/b"}),
                              ("post", f"/admin/seo/landing/{lid}/rollback", {"version": 1}),
                              ("put", "/admin/seo/settings", {"trips": {"robotsExtra": ""}}),
                              ("get", "/admin/seo/roles/users", None), ("delete", f"/admin/seo/landing/{lid}", None)]:
        res = getattr(api.as_(editor), method)(url, **({"json": body} if body is not None else {}))
        assert res.status_code == 403, (url, res.status_code)
    assert api.as_(manager).post("/admin/seo/redirects", json={"site": "trips", "source": "/a", "target": "/b"}).status_code == 201
    assert api.as_(manager).post(f"/admin/seo/landing/{lid}/publish").status_code == 403
    lp = seo_landing._get(db, lid)
    path = _ready(db, lp)
    assert api.as_(publisher).post(f"/admin/seo/landing/{lid}/publish").status_code == 200
    # A live page: only a Publisher changes it (content and its SEO texts).
    assert api.as_(editor).patch(f"/admin/seo/landing/{lid}", json={"locales": {"en": {"h1": "Changed"}}}).status_code == 403
    assert api.as_(editor).put("/admin/seo/pages", json={"site": "trips", "path": path, "locale": "en", "title": "X" * 40}).status_code == 403
    assert api.as_(publisher).patch(f"/admin/seo/landing/{lid}", json={"locales": {"en": {"h1": "Changed"}}}).status_code == 200
    assert api.as_(master).get("/admin/seo/me").json()["role_key"] == "super_admin"


def test_super_admin_defines_roles(api, db):
    master = _user(db, "master", role="admin")
    staff = _user(db, "writer")
    res = api.as_(master).post("/admin/seo/roles", json={"name": "Translator", "permissions": ["edit", "preview"]})
    assert res.status_code == 201 and res.json()["key"] == "translator"
    assert api.as_(master).put(f"/admin/seo/roles/users/{staff.id}", json={"role_key": "translator"}).status_code == 200
    assert api.as_(staff).get("/admin/seo/me").json()["permissions"] == ["edit", "preview"]
    assert api.as_(staff).post("/admin/seo/landing", json={"site": "trips", "page_type": "country", "country": "Peru"}).status_code == 403
    assert api.as_(master).delete("/admin/seo/roles/translator").status_code == 422  # still assigned
    assert api.as_(master).delete("/admin/seo/roles/publisher").status_code == 422  # spec role
    assert api.as_(master).put("/admin/seo/roles/super_admin", json={"name": "Super Admin", "permissions": ["edit"]}).status_code == 422
    assert api.as_(master).put(f"/admin/seo/roles/users/{master.id}", json={"role_key": "translator"}).status_code == 422
    users = {u["id"]: u["role_key"] for u in api.as_(master).get("/admin/seo/roles/users").json()["items"]}
    assert users == {"master": "super_admin", "writer": "translator"}


# ─────────────────────────────────────────────────────────── workflow (Phase 5)

def test_workflow_submit_approve_return_publish(api, db):
    master = _user(db, "master", role="admin")
    editor = _user(db, "editor", seo_role="content_editor")
    lp = seo_landing.create(db, "trips", "city", _dest(db).id)
    res = api.as_(editor).post(f"/admin/seo/landing/{lp.id}/submit")
    assert res.status_code == 422 and "Cannot submit" in res.json()["detail"]  # automated validation first
    _ready(db, lp)
    assert api.as_(editor).post(f"/admin/seo/landing/{lp.id}/submit").json()["status"] == "review"
    assert api.as_(master).post(f"/admin/seo/landing/{lp.id}/return", json={"comment": ""}).status_code == 422
    back = api.as_(master).post(f"/admin/seo/landing/{lp.id}/return", json={"comment": "Shorten the intro"}).json()
    assert back["status"] == "draft" and back["workflow"]["review_comment"] == "Shorten the intro"
    api.as_(editor).post(f"/admin/seo/landing/{lp.id}/submit")
    api.as_(master).put("/admin/seo/workflow", json={"requireReview": True})
    res = api.as_(master).post(f"/admin/seo/landing/{lp.id}/publish")
    assert res.status_code == 422 and "approved" in res.json()["detail"]
    ok = api.as_(master).post(f"/admin/seo/landing/{lp.id}/approve").json()
    assert ok["workflow"]["approved_by"] == "Master"
    assert api.as_(master).post(f"/admin/seo/landing/{lp.id}/publish").json()["status"] == "published"
    actions = [a["action"] for a in seo_history.audit_list(db, entity_id=lp.id)]
    assert actions[:6] == ["landing.publish", "landing.approve", "landing.submit", "landing.return", "landing.submit"][:6] or \
        {"landing.publish", "landing.approve", "landing.return", "landing.submit"} <= set(actions)
    assert all(a["user"] for a in seo_history.audit_list(db, entity_id=lp.id))


# ─────────────────────────────────────────────────────────── versions (Phase 5)

def test_versions_diff_and_rollback(api, db):
    master = _user(db, "master", role="admin")
    c = api.as_(master)
    lid = c.post("/admin/seo/landing", json={"site": "trips", "page_type": "city", "destination_id": _dest(db).id}).json()["id"]
    lp = seo_landing._get(db, lid)
    _ready(db, lp)
    c.post(f"/admin/seo/landing/{lid}/publish")
    c.patch(f"/admin/seo/landing/{lid}", json={"locales": {"en": {"h1": "New heading", "city_slug": "lima-city"}}})
    items = c.get(f"/admin/seo/landing/{lid}/versions").json()["items"]
    assert [i["action"] for i in items[:3]] == ["landing.update", "landing.publish", "landing.create"]
    changes = {ch["field"]: ch for ch in c.get(f"/admin/seo/landing/{lid}/versions/{items[0]['number']}/diff").json()["changes"]}
    assert changes["locales.en.h1"]["after"] == "New heading"
    assert changes["locales.en.path"]["after"] == "/destinations/peru/lima-city"
    res = c.post(f"/admin/seo/landing/{lid}/rollback", json={"version": items[1]["number"]})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["locales"]["en"]["h1"] == "Architecture trips to Lima" and body["locales"]["en"]["path"] == "/destinations/peru/lima"
    assert body["status"] == "published"  # status kept
    assert c.get(f"/admin/seo/landing/{lid}/versions").json()["items"][0]["action"].startswith("rollback to v")
    assert seo_pages.get_rows(db, "trips", "/destinations/peru/lima")["en"].title == "T" * 40  # metadata back on its path
    assert c.post(f"/admin/seo/landing/{lid}/rollback", json={"version": 999}).status_code == 404


# ─────────────────────────────────────────────────────────── previews / cache (Phase 5)

def test_signed_previews_and_content_version(api, db):
    master = _user(db, "master", role="admin")
    c = api.as_(master)
    lid = c.post("/admin/seo/landing", json={"site": "trips", "page_type": "city", "destination_id": _dest(db).id}).json()["id"]
    seo_landing.update(db, lid, {"locales": {"en": {"h1": "Draft heading"}}})
    token = c.post(f"/admin/seo/landing/{lid}/preview", json={"locale": "en"}).json()["token"]
    page = c.get("/public/seo/landing/preview", params={"token": token}).json()
    assert page["h1"] == "Draft heading" and page["preview"] is True and page["alternates"] == {}
    assert c.get("/public/seo/landing", params={"site": "trips", "locale": "en", "path": "/destinations/peru/lima"}).status_code == 404
    bad = token[:-2] + ("A" if token[-1] != "A" else "B") + token[-1]
    assert c.get("/public/seo/landing/preview", params={"token": bad}).status_code == 404
    expired, _ = seo_history.preview_token(lid, "en", now=time.time() - 3 * 3600)
    assert c.get("/public/seo/landing/preview", params={"token": expired}).status_code == 404
    v1 = c.get("/public/seo/version", params={"site": "trips"}).json()["version"]
    c.post("/admin/seo/redirects", json={"site": "trips", "source": "/x", "target": "/about"})
    assert c.get("/public/seo/version", params={"site": "trips"}).json()["version"] > v1
    assert c.get("/public/seo/version", params={"site": "tours"}).json()["version"] == 0


# ─────────────────────────────────────────────────────────── multilingual (Phase 4)

def test_translated_language_has_own_slugs_and_needs_review(api, db, monkeypatch):
    from backend.we_travel_service.app import cms_json_translation

    tr = {"Spain": "España", "Seville": "Sevilla", "Architecture in Seville": "Arquitectura en Sevilla"}
    monkeypatch.setattr(cms_json_translation, "translate_cms_text", lambda text, lang: tr.get(text, f"[{lang}] {text}"))
    master = _user(db, "master", role="admin")
    c = api.as_(master)
    lp = seo_landing.create(db, "tours", "city", _dest(db, "Seville", "Spain").id)
    _ready(db, lp, h1="Architecture in Seville")
    c.post(f"/admin/seo/landing/{lp.id}/publish")
    es = c.post(f"/admin/seo/landing/{lp.id}/translate", json={"locale": "es"}).json()["locales"]["es"]
    assert es["path"] == "/destinations/espana/sevilla" and es["h1"] == "Arquitectura en Sevilla" and es["status"] == "draft"
    row = seo_pages.get_rows(db, "tours", "/destinations/espana/sevilla")["es"]
    assert row.status == "draft" and row.title.startswith("[ESP]")  # machine-translated SEO texts: a draft
    seo_media.save_texts(db, HERO, {"alt": {"es": "Alt es"}})
    # The page is live: an unreviewed translation cannot go live with it.
    res = c.patch(f"/admin/seo/landing/{lp.id}", json={"locales": {"es": {"status": "published"}}})
    assert res.status_code == 422
    assert "[es] Machine-translated" in res.json()["detail"] and "[es] The SEO texts are a draft" in res.json()["detail"]
    page = c.get("/public/seo/landing", params={"site": "tours", "locale": "en", "path": lp.locales[0].path}).json()
    assert page["alternates"] == {"en": "/destinations/spain/seville"}  # hreflang: published versions only
    assert c.get("/public/seo/landing", params={"site": "tours", "locale": "es", "path": "/destinations/espana/sevilla"}).status_code == 404
    c.patch(f"/admin/seo/landing/{lp.id}", json={"locales": {"es": {"machine_translated": False}}})
    c.put("/admin/seo/pages", json={"site": "tours", "path": "/destinations/espana/sevilla", "locale": "es",
                                    "title": "Tours de arquitectura en Sevilla", "description": "E" * 120, "status": "published"})
    res = c.patch(f"/admin/seo/landing/{lp.id}", json={"locales": {"es": {"status": "published"}}})
    assert res.status_code == 200, res.text
    assert res.json()["locales"]["es"]["status"] == "published"
    page = c.get("/public/seo/landing", params={"site": "tours", "locale": "en", "path": lp.locales[0].path}).json()
    assert page["alternates"] == {"en": "/destinations/spain/seville", "es": "/destinations/espana/sevilla"}


# ─────────────────────────────────────────────────────────── score / blocking (Phase 6)

def test_duplicate_canonical_blocks_publishing(db):
    a = seo_landing.create(db, "trips", "city", _dest(db, "Lima", "Peru").id)
    b = seo_landing.create(db, "trips", "city", _dest(db, "Cusco", "Peru").id)
    pa, pb = _ready(db, a, h1="A heading"), _ready(db, b, h1="B heading")
    for path in (pa, pb):
        seo_pages.upsert(db, "trips", path, "en", {"canonical_url": "https://example.com/destinations/peru"})
    assert any("same canonical URL" in e for e in seo_landing.validate(db, b)["errors"])


def test_live_score_preview_does_not_save(api, db):
    master = _user(db, "master", role="admin")
    lp = seo_landing.create(db, "trips", "city", _dest(db).id)
    before = seo_landing.score(db, lp)["total"]
    res = api.as_(master).post(f"/admin/seo/landing/{lp.id}/score-preview", json={
        "locale": "en", "seo": {"title": "T" * 40, "description": "D" * 120},
        "texts": {"intro": "<p>Written for Lima only.</p>"}}).json()
    original = next(i for i in res["items"] if i["key"] == "original_content")
    assert res["total"] == before + 20 + 15 and original["ok"]  # meta title + description + own text, unsaved
    assert seo_pages.get_rows(db, "trips", lp.locales[0].path) == {}
    assert seo_landing._get(db, lp.id).locales[0].intro is None


def test_dashboard_counts_and_attention(api, db):
    master = _user(db, "master", role="admin")
    a = seo_landing.create(db, "trips", "city", _dest(db, "Lima", "Peru").id)
    seo_landing.create(db, "trips", "country", country="Peru")
    _ready(db, a)
    seo_landing.set_status(db, a.id, "published")
    body = api.as_(master).get("/admin/seo/dashboard", params={"site": "trips"}).json()
    assert body["counts"] == {"total": 2, "draft": 1, "review": 0, "published": 1, "archived": 0}
    assert [x["name"] for x in body["attention"]] == ["Lima", "Peru"] or {x["name"] for x in body["attention"]} >= {"Peru"}
    assert body["integrations"]["gsc"]["connected"] is False and "GSC_PROPERTY_TRIPS" in body["integrations"]["gsc"]["reason"]


def test_google_reports_not_connected_then_mocked(api, db, monkeypatch):
    master = _user(db, "master", role="admin")
    c = api.as_(master)
    for k in ("GOOGLE_SEO_SERVICE_ACCOUNT_JSON", "GOOGLE_SEO_REFRESH_TOKEN", "GSC_PROPERTY_TOURS", "GA4_PROPERTY_TOURS"):
        monkeypatch.delenv(k, raising=False)
    body = c.get("/admin/seo/analytics", params={"site": "tours"}).json()
    assert body["gsc"] == {"connected": False, "reason": "GSC_PROPERTY_TOURS is not set."}
    assert body["ga4"]["connected"] is False  # never placeholder numbers
    monkeypatch.setenv("GOOGLE_SEO_REFRESH_TOKEN", "r")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "s")
    monkeypatch.setenv("GSC_PROPERTY_TOURS", "sc-domain:example.com")
    monkeypatch.setenv("GA4_PROPERTY_TOURS", "123")
    monkeypatch.setattr(seo_analytics, "access_token", lambda: "tok")

    def fake_post(url, body, headers=None, form=False, timeout=30):
        if "searchAnalytics" in url and body["dimensions"] == ["page"]:
            return {"rows": [{"keys": ["https://example.com/es/destinations/espana/sevilla"], "clicks": 5, "impressions": 100, "position": 4.0},
                             {"keys": ["https://example.com/destinations/spain/seville/"], "clicks": 5, "impressions": 100, "position": 8.0}]}
        if "searchAnalytics" in url:
            return {"rows": [{"keys": ["https://example.com/destinations/spain/seville", "seville architecture tour"], "clicks": 3, "impressions": 40}]}
        if "runReport" in url and len(body["dimensions"]) == 1:
            return {"rows": [{"dimensionValues": [{"value": "/destinations/spain/seville"}], "metricValues": [{"value": "12"}]}]}
        return {"rows": [{"dimensionValues": [{"value": "generate_lead"}, {"value": "/destinations/spain/seville"}], "metricValues": [{"value": "2"}]},
                         {"dimensionValues": [{"value": "purchase"}, {"value": "/destinations/spain/seville"}], "metricValues": [{"value": "1"}]}]}
    monkeypatch.setattr(seo_analytics, "_post", fake_post)
    body = c.get("/admin/seo/analytics", params={"site": "tours", "refresh": True}).json()
    gsc = body["gsc"]
    assert gsc["totals"] == {"clicks": 10, "impressions": 200, "ctr": 0.05}
    seville = gsc["pages"]["/destinations/spain/seville"]
    assert seville["position"] == 8.0 and seville["queries"][0]["query"] == "seville architecture tour"
    assert gsc["pages"]["/destinations/espana/sevilla"]["position"] == 4.0  # language prefix removed
    assert body["ga4"]["totals"] == {"organic_sessions": 12, "enquiries": 2, "bookings": 1}
    again = c.get("/admin/seo/analytics", params={"site": "tours"}).json()
    assert again["gsc"]["cached"] is True


def test_pagespeed_feeds_the_mobile_score_item(api, db, monkeypatch):
    master = _user(db, "master", role="admin")
    monkeypatch.setenv("TRIPS_SITE_URL", "https://trips.example.com")
    lp = seo_landing.create(db, "trips", "city", _dest(db).id)
    _ready(db, lp)
    seo_landing.set_status(db, lp.id, "published")
    calls = []

    def fake(url, timeout=90):
        calls.append(url.full_url)
        import io
        import json as j
        return io.BytesIO(j.dumps({"lighthouseResult": {"categories": {"performance": {"score": 0.82}},
                                                         "audits": {"largest-contentful-paint": {"displayValue": "2.1 s"}}}}).encode())
    monkeypatch.setattr(seo_analytics.urllib.request, "urlopen", fake)
    from backend.we_travel_service.app import public_urls
    monkeypatch.setattr(public_urls, "trips_site_base", lambda once=True: "https://trips.example.com")
    res = api.as_(master).post(f"/admin/seo/landing/{lp.id}/performance-check", json={"locale": "en"})
    assert res.status_code == 200, res.text
    assert res.json()["score"] == 82 and "strategy=mobile" in calls[0] and "trips.example.com%2Fdestinations%2Fperu%2Flima" in calls[0]
    item = next(i for i in seo_landing.score(db, seo_landing._get(db, lp.id))["items"] if i["key"] == "mobile_performance")
    assert item["ok"] is True

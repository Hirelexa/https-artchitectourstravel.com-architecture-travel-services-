"""SEO Management API (Phase 1) — see app/seo_pages.py.

Public (websites, no login): only published rows, never the editorial keywords.
    GET /api/v1/public/seo/pages?site=trips|tours&locale=en|es|fr|pt|ca
Admin (Admin Portal login, staff):
    GET    /api/v1/admin/seo/pages?site=&path=      every language of one URL
    GET    /api/v1/admin/seo/pages/list?site=&locale=&q=
    PUT    /api/v1/admin/seo/pages                  create / update one language
    DELETE /api/v1/admin/seo/pages?site=&path=&locale=
    GET    /api/v1/admin/seo/settings               robots.txt rules per site
    PUT    /api/v1/admin/seo/settings
    POST   /api/v1/admin/seo/translate              machine translation of texts (the
                                                    existing auto-translate) — returned
                                                    for review, never saved
"""
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ... import seo_pages
from ...db_config import get_db
from ...middleware.auth import require_staff

public_router = APIRouter()
admin_router = APIRouter(dependencies=[Depends(require_staff)])


def _bad_request(exc: Exception):
    raise HTTPException(status_code=422, detail=str(exc))


@public_router.get("/pages")
def public_pages(site: str = Query(...), locale: str = Query("en"), db: Session = Depends(get_db)):
    try:
        pages = seo_pages.public_map(db, site, locale)
        robots = seo_pages.get_settings(db)[seo_pages._check_site(site)]
    except seo_pages.SeoValidationError as exc:
        _bad_request(exc)
    return {"site": site, "locale": locale, "pages": pages, "robots": {"extra": robots.get("robotsExtra") or ""}}


@admin_router.get("/pages")
def admin_page(site: str = Query(...), path: str = Query(...), db: Session = Depends(get_db)):
    try:
        rows = seo_pages.get_rows(db, site, path)
    except seo_pages.SeoValidationError as exc:
        _bad_request(exc)
    return {
        "site": site, "path": seo_pages.normalise_path(path),
        "locales": {loc: (seo_pages.to_admin(rows[loc]) if loc in rows else None) for loc in seo_pages.LOCALES},
    }


@admin_router.get("/pages/list")
def admin_list(site: Optional[str] = None, locale: Optional[str] = None, q: Optional[str] = None,
               db: Session = Depends(get_db)):
    try:
        return {"items": seo_pages.list_rows(db, site, locale, q)}
    except seo_pages.SeoValidationError as exc:
        _bad_request(exc)


@admin_router.put("/pages")
def admin_save(payload: dict = Body(...), db: Session = Depends(get_db), user=Depends(require_staff)):
    try:
        row, warnings = seo_pages.upsert(
            db, payload.get("site"), payload.get("path"), payload.get("locale"),
            {k: v for k, v in payload.items() if k not in ("site", "path", "locale", "id")},
            user_id=getattr(user, "id", None),
        )
    except seo_pages.SeoValidationError as exc:
        _bad_request(exc)
    return {"page": seo_pages.to_admin(row), "warnings": warnings}


@admin_router.delete("/pages")
def admin_delete(site: str = Query(...), path: str = Query(...), locale: Optional[str] = None,
                 db: Session = Depends(get_db)):
    try:
        return {"deleted": seo_pages.delete(db, site, path, locale)}
    except seo_pages.SeoValidationError as exc:
        _bad_request(exc)


@admin_router.get("/settings")
def admin_settings(db: Session = Depends(get_db)):
    return seo_pages.get_settings(db)


@admin_router.put("/settings")
def admin_save_settings(payload: dict = Body(...), db: Session = Depends(get_db)):
    try:
        return seo_pages.set_settings(db, payload)
    except seo_pages.SeoValidationError as exc:
        _bad_request(exc)


_TRANSLATABLE = ("title", "description", "og_title", "og_description", "breadcrumb_label")


@admin_router.post("/translate")
def admin_translate(payload: dict = Body(...)):
    """{"locale": "es", "fields": {"title": "…", …}} → the same fields machine
    translated with the CMS auto-translate (URLs / emails / codes kept). Nothing
    is saved: the editor shows the result for review."""
    from ...cms_json_translation import translate_cms_text

    try:
        locale = seo_pages._check_locale(payload.get("locale") or "")
    except seo_pages.SeoValidationError as exc:
        _bad_request(exc)
    if locale == "en":
        return {"locale": locale, "fields": {}}
    target = seo_pages.CMS_LANG[locale]
    fields = payload.get("fields") or {}
    out = {}
    for name in _TRANSLATABLE:
        value = fields.get(name)
        if isinstance(value, str) and value.strip():
            out[name] = translate_cms_text(value, target)
    return {"locale": locale, "fields": out}


# ═══════════════════════════════════════════ Phase 2 ═══════════════════════════
# Landing pages (app/seo_landing.py), redirects (app/seo_redirects.py), image
# texts (app/seo_media.py), overview (app/seo_overview.py), trip & tour SEO.
from ... import models, seo_landing, seo_media, seo_overview, seo_redirects  # noqa: E402


def _landing_error(exc: Exception):
    status = 409 if isinstance(exc, seo_landing.LandingConflict) else 422
    if str(exc) == "Landing page not found.":
        status = 404
    raise HTTPException(status_code=status, detail=str(exc))


@admin_router.get("/landing/options")
def landing_options(db: Session = Depends(get_db)):
    """Cities (the destinations master) and countries for "+ Create"."""
    rows = db.query(models.Destination).order_by(models.Destination.country, models.Destination.name).all()
    cities = [{"id": d.id, "slug": d.slug, "name": d.name, "country": d.country, "type": d.destination_type}
              for d in rows if d.name and d.country]
    countries = sorted({d["country"] for d in cities})
    return {"cities": cities, "countries": countries}


@admin_router.get("/landing")
def landing_list(site: Optional[str] = None, type: Optional[str] = None, country: Optional[str] = None,
                 locale: Optional[str] = None, status: Optional[str] = None, q: Optional[str] = None,
                 db: Session = Depends(get_db)):
    return {"items": seo_landing.list_pages(db, site, type, country, locale, status, q)}


@admin_router.post("/landing", status_code=201)
def landing_create(payload: dict = Body(...), db: Session = Depends(get_db), user=Depends(require_staff)):
    try:
        lp = seo_landing.create(db, payload.get("site"), payload.get("page_type"), payload.get("destination_id"),
                                payload.get("country"), user_id=getattr(user, "id", None))
    except seo_landing.LandingError as exc:
        _landing_error(exc)
    return seo_landing.to_admin(db, lp, full=True)


@admin_router.get("/landing/{landing_id}")
def landing_get(landing_id: str, db: Session = Depends(get_db)):
    try:
        return seo_landing.to_admin(db, seo_landing._get(db, landing_id), full=True)
    except seo_landing.LandingError as exc:
        _landing_error(exc)


@admin_router.patch("/landing/{landing_id}")
def landing_update(landing_id: str, payload: dict = Body(...), db: Session = Depends(get_db), user=Depends(require_staff)):
    try:
        lp, notes = seo_landing.update(db, landing_id, payload, user_id=getattr(user, "id", None))
    except seo_landing.LandingError as exc:
        db.rollback()
        _landing_error(exc)
    return {**seo_landing.to_admin(db, lp, full=True), "notes": notes}


@admin_router.post("/landing/{landing_id}/status")
def landing_status(landing_id: str, payload: dict = Body(...), db: Session = Depends(get_db), user=Depends(require_staff)):
    try:
        lp, notes = seo_landing.set_status(db, landing_id, payload.get("status"), user_id=getattr(user, "id", None))
    except seo_landing.LandingError as exc:
        db.rollback()
        _landing_error(exc)
    return {**seo_landing.to_admin(db, lp, full=True), "notes": notes}


@admin_router.post("/landing/{landing_id}/translate")
def landing_translate(landing_id: str, payload: dict = Body(...), db: Session = Depends(get_db), user=Depends(require_staff)):
    try:
        seo_landing.translate_locale(db, landing_id, (payload.get("locale") or "").lower(), user_id=getattr(user, "id", None))
        return seo_landing.to_admin(db, seo_landing._get(db, landing_id), full=True)
    except seo_landing.LandingError as exc:
        db.rollback()
        _landing_error(exc)


@admin_router.delete("/landing/{landing_id}")
def landing_delete(landing_id: str, db: Session = Depends(get_db)):
    try:
        seo_landing.delete(db, landing_id)
    except seo_landing.LandingError as exc:
        _landing_error(exc)
    return {"deleted": True}


@public_router.get("/landing")
def public_landing(site: str = Query(...), locale: str = Query("en"), path: str = Query(...), db: Session = Depends(get_db)):
    page = seo_landing.public_get(db, site, locale.lower(), path)
    if page is None:
        # Same page, other language slugs: the website answers with a 301.
        other = seo_landing.public_alternate(db, site, locale.lower(), path)
        if other:
            return {"redirect": other}
        raise HTTPException(status_code=404, detail="Not found")
    return page


@public_router.get("/landing/list")
def public_landing_list(site: str = Query(...), locale: str = Query("en"), db: Session = Depends(get_db)):
    return {"items": seo_landing.public_list(db, site, locale.lower())}


# ── redirects ────────────────────────────────────────────────────────────────
@admin_router.get("/redirects")
def redirects_list(site: Optional[str] = None, q: Optional[str] = None, db: Session = Depends(get_db)):
    return {"items": seo_redirects.list_all(db, site, q)}


@admin_router.post("/redirects", status_code=201)
@admin_router.put("/redirects/{redirect_id}")
def redirects_save(payload: dict = Body(...), redirect_id: Optional[str] = None, db: Session = Depends(get_db),
                   user=Depends(require_staff)):
    try:
        row, notes = seo_redirects.save(db, payload.get("site"), payload.get("source"), payload.get("target"),
                                        payload.get("code") or 301, payload.get("locale"), reason="manual",
                                        user_id=getattr(user, "id", None), redirect_id=redirect_id)
    except seo_redirects.SeoRedirectError as exc:
        db.rollback()
        _bad_request(exc)
    seo_overview.clear_cache()
    return {"redirect": seo_redirects.to_dict(row), "notes": notes}


@admin_router.delete("/redirects/{redirect_id}")
def redirects_delete(redirect_id: str, db: Session = Depends(get_db)):
    if not seo_redirects.delete(db, redirect_id):
        raise HTTPException(status_code=404, detail="Redirect not found")
    return {"deleted": True}


@public_router.get("/redirects")
def public_redirects(site: str = Query(...), db: Session = Depends(get_db)):
    try:
        return {"items": seo_redirects.public_list(db, site)}
    except seo_redirects.SeoRedirectError as exc:
        _bad_request(exc)


# ── image texts ──────────────────────────────────────────────────────────────
@admin_router.get("/media")
def media_list(site: Optional[str] = None, missing: Optional[str] = None, q: Optional[str] = None,
               db: Session = Depends(get_db)):
    return {"items": seo_media.media_list(db, site, missing, q)}


@admin_router.put("/media")
def media_save(payload: dict = Body(...), db: Session = Depends(get_db), user=Depends(require_staff)):
    try:
        row = seo_media.save_texts(db, payload.get("url"), payload, user_id=getattr(user, "id", None))
    except seo_pages.SeoValidationError as exc:
        db.rollback()
        _bad_request(exc)
    return {"url": row.url, **seo_media.texts_of(row)}


@public_router.get("/media")
def public_media(url: str = Query(...), db: Session = Depends(get_db)):
    row = seo_media.find(db, url)
    return {"url": url, "alt": (row.alt or {}) if row else {}, "caption": (row.caption or {}) if row else {}}


# ── overview / trip & tour SEO ───────────────────────────────────────────────
@admin_router.get("/overview")
def seo_overview_get(site: str = Query("trips"), refresh: bool = False, db: Session = Depends(get_db)):
    if refresh:
        seo_overview.clear_cache()
    try:
        return seo_overview.overview(db, site)
    except ValueError as exc:
        _bad_request(exc)


@admin_router.get("/trips-tours")
def trips_tours(site: str = Query("trips"), q: Optional[str] = None, db: Session = Depends(get_db)):
    """Trips (Trips site, /trips/<slug>) or tours (Tours site, /tour/<slug>)
    with the languages that have their own meta title + description."""
    prefix = "/trips/" if site == "trips" else "/tour/"
    locales = seo_overview.SITE_LOCALES.get(site, ("en",))
    rows = db.query(models.SeoPage).filter(models.SeoPage.site == site, models.SeoPage.path.like(f"{prefix}%")).all()
    done = {}
    for r in rows:
        if r.title and r.description:
            done.setdefault(r.path, set()).add(r.locale)
    items = []
    want = seo_landing.site_trip_type(site)
    for trip in db.query(models.Trip).filter(models.Trip.slug.isnot(None)).order_by(models.Trip.title).all():
        if seo_landing.trip_type_of(trip) not in ("both", want):
            continue
        if q and q.lower() not in f"{trip.title} {trip.slug}".lower():
            continue
        path = seo_pages.normalise_path(prefix + trip.slug)
        status = trip.status.value if hasattr(trip.status, "value") else trip.status
        items.append({"id": trip.id, "title": trip.title, "slug": trip.slug, "status": status, "path": path,
                      "seo_locales": sorted(done.get(path, set())), "locales": list(locales)})
    return {"items": items}

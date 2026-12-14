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
import os
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ... import seo_history, seo_pages
from ...db_config import get_db
from ...seo_access import SeoActor, need, seo_actor

public_router = APIRouter()
# Phase 5: every admin route needs an SEO role (app/seo_access.py); writes
# need the permission of the spec's matrix (need(...)).
admin_router = APIRouter(dependencies=[Depends(seo_actor)])


def _done(db: Session, actor, action: str, site: Optional[str], entity_type: str, entity_id: Optional[str] = None,
          detail: Optional[dict] = None, lp=None) -> None:
    """After a successful change: audit log, landing page version, and the
    websites' content version (they refresh their cached SEO data)."""
    seo_history.audit(db, actor, action, entity_type, entity_id, site, detail)
    if lp is not None:
        seo_history.snapshot(db, lp, action, actor)
    seo_history.bump(db, site)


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


def _live_landing_path(db: Session, site, path, locale) -> bool:
    """`path` is a published language version of a published landing page."""
    from ... import models as m

    loc = db.query(m.SeoLandingLocale).filter(m.SeoLandingLocale.site == site, m.SeoLandingLocale.locale == locale,
                                              m.SeoLandingLocale.path == seo_pages.normalise_path(path or "/")).first()
    return bool(loc and loc.status == "published" and loc.landing.status == "published")


@admin_router.put("/pages")
def admin_save(payload: dict = Body(...), db: Session = Depends(get_db), actor: SeoActor = Depends(need("edit"))):
    if _live_landing_path(db, payload.get("site"), payload.get("path"), (payload.get("locale") or "").lower()) \
            and not actor.can("publish"):
        raise HTTPException(status_code=403, detail="This landing page is live: only a Publisher can change its SEO texts.")
    try:
        row, warnings = seo_pages.upsert(
            db, payload.get("site"), payload.get("path"), payload.get("locale"),
            {k: v for k, v in payload.items() if k not in ("site", "path", "locale", "id")},
            user_id=actor.user_id,
        )
    except seo_pages.SeoValidationError as exc:
        _bad_request(exc)
    _done(db, actor, "seo.save", row.site, "page", f"{row.path} ({row.locale})")
    return {"page": seo_pages.to_admin(row), "warnings": warnings}


@admin_router.delete("/pages")
def admin_delete(site: str = Query(...), path: str = Query(...), locale: Optional[str] = None,
                 db: Session = Depends(get_db), actor: SeoActor = Depends(need("edit"))):
    if _live_landing_path(db, site, path, (locale or "").lower()) and not actor.can("publish"):
        raise HTTPException(status_code=403, detail="This landing page is live: only a Publisher can change its SEO texts.")
    try:
        deleted = seo_pages.delete(db, site, path, locale)
    except seo_pages.SeoValidationError as exc:
        _bad_request(exc)
    _done(db, actor, "seo.delete", site, "page", f"{path} ({locale or 'all'})")
    return {"deleted": deleted}


@admin_router.get("/settings")
def admin_settings(db: Session = Depends(get_db)):
    return seo_pages.get_settings(db)


@admin_router.put("/settings")
def admin_save_settings(payload: dict = Body(...), db: Session = Depends(get_db),
                        actor: SeoActor = Depends(need("redirects"))):
    try:
        out = seo_pages.set_settings(db, payload)
    except seo_pages.SeoValidationError as exc:
        _bad_request(exc)
    _done(db, actor, "robots.save", None, "settings", "robots")
    return out


_TRANSLATABLE = ("title", "description", "og_title", "og_description", "breadcrumb_label")


@admin_router.post("/translate")
def admin_translate(payload: dict = Body(...), _actor: SeoActor = Depends(need("edit"))):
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
def landing_create(payload: dict = Body(...), db: Session = Depends(get_db), actor: SeoActor = Depends(need("create"))):
    try:
        lp = seo_landing.create(db, payload.get("site"), payload.get("page_type"), payload.get("destination_id"),
                                payload.get("country"), user_id=actor.user_id)
    except seo_pages.SeoValidationError as exc:  # landing + block errors
        _landing_error(exc)
    _done(db, actor, "landing.create", lp.site, "landing", lp.id, {"country": lp.country, "type": lp.page_type}, lp=lp)
    return seo_landing.to_admin(db, lp, full=True)


def _landing_for_edit(db: Session, landing_id: str, actor: SeoActor):
    """Editing a live page changes the website: Publisher (publish) only."""
    try:
        lp = seo_landing._get(db, landing_id)
    except seo_pages.SeoValidationError as exc:
        _landing_error(exc)
    if lp.status == "published" and not actor.can("publish"):
        raise HTTPException(status_code=403, detail="This page is live: only a Publisher can change it. Ask a Publisher, or have it unpublished first.")
    return lp


@admin_router.get("/landing/{landing_id}")
def landing_get(landing_id: str, db: Session = Depends(get_db)):
    try:
        return seo_landing.to_admin(db, seo_landing._get(db, landing_id), full=True)
    except seo_pages.SeoValidationError as exc:  # landing + block errors
        _landing_error(exc)


@admin_router.patch("/landing/{landing_id}")
def landing_update(landing_id: str, payload: dict = Body(...), db: Session = Depends(get_db),
                   actor: SeoActor = Depends(need("edit"))):
    _landing_for_edit(db, landing_id, actor)
    try:
        lp, notes = seo_landing.update(db, landing_id, payload, user_id=actor.user_id)
    except seo_pages.SeoValidationError as exc:  # landing + block errors
        db.rollback()
        _landing_error(exc)
    _done(db, actor, "landing.update", lp.site, "landing", lp.id, {"fields": sorted(payload)}, lp=lp)
    return {**seo_landing.to_admin(db, lp, full=True), "notes": notes}


@admin_router.post("/landing/{landing_id}/status")
def landing_status(landing_id: str, payload: dict = Body(...), db: Session = Depends(get_db),
                   actor: SeoActor = Depends(seo_actor)):
    """published / draft (unpublish) / archived: Publisher; review = submit."""
    status = payload.get("status")
    if status == "review":
        return landing_submit(landing_id, db, need("edit")(actor))
    if status == "published":
        return landing_publish(landing_id, db, need("publish")(actor))
    need("publish")(actor)
    try:
        lp, notes = seo_landing.set_status(db, landing_id, status, user_id=actor.user_id)
    except seo_pages.SeoValidationError as exc:  # landing + block errors
        db.rollback()
        _landing_error(exc)
    _done(db, actor, {"draft": "landing.unpublish", "archived": "landing.archive"}.get(status, f"landing.{status}"),
          lp.site, "landing", lp.id, {"notes": notes} if notes else None, lp=lp)
    return {**seo_landing.to_admin(db, lp, full=True), "notes": notes}


@admin_router.post("/landing/{landing_id}/submit")
def landing_submit(landing_id: str, db: Session = Depends(get_db), actor: SeoActor = Depends(need("edit"))):
    """Draft → automated validation → Review."""
    try:
        lp = seo_landing.submit(db, landing_id, user_id=actor.user_id)
    except seo_pages.SeoValidationError as exc:
        db.rollback()
        _landing_error(exc)
    _done(db, actor, "landing.submit", lp.site, "landing", lp.id, lp=lp)
    return {**seo_landing.to_admin(db, lp, full=True), "notes": []}


@admin_router.post("/landing/{landing_id}/approve")
def landing_approve(landing_id: str, db: Session = Depends(get_db), actor: SeoActor = Depends(need("approve"))):
    try:
        lp = seo_landing.approve(db, landing_id, user_id=actor.user_id)
    except seo_pages.SeoValidationError as exc:
        db.rollback()
        _landing_error(exc)
    _done(db, actor, "landing.approve", lp.site, "landing", lp.id)
    return {**seo_landing.to_admin(db, lp, full=True), "notes": []}


@admin_router.post("/landing/{landing_id}/return")
def landing_return(landing_id: str, payload: dict = Body(...), db: Session = Depends(get_db),
                   actor: SeoActor = Depends(need("approve"))):
    """Review → Draft, with a comment saying what to correct."""
    try:
        lp = seo_landing.return_for_correction(db, landing_id, payload.get("comment") or "", user_id=actor.user_id)
    except seo_pages.SeoValidationError as exc:
        db.rollback()
        _landing_error(exc)
    _done(db, actor, "landing.return", lp.site, "landing", lp.id, {"comment": lp.review_comment}, lp=lp)
    return {**seo_landing.to_admin(db, lp, full=True), "notes": []}


@admin_router.post("/landing/{landing_id}/publish")
def landing_publish(landing_id: str, db: Session = Depends(get_db), actor: SeoActor = Depends(need("publish"))):
    try:
        lp, notes = seo_landing.publish(db, landing_id, user_id=actor.user_id)
    except seo_pages.SeoValidationError as exc:
        db.rollback()
        _landing_error(exc)
    _done(db, actor, "landing.publish", lp.site, "landing", lp.id, {"notes": notes} if notes else None, lp=lp)
    return {**seo_landing.to_admin(db, lp, full=True), "notes": notes}


@admin_router.post("/landing/{landing_id}/translate")
def landing_translate(landing_id: str, payload: dict = Body(...), db: Session = Depends(get_db),
                      actor: SeoActor = Depends(need("edit"))):
    _landing_for_edit(db, landing_id, actor)
    locale = (payload.get("locale") or "").lower()
    try:
        seo_landing.translate_locale(db, landing_id, locale, user_id=actor.user_id)
        lp = seo_landing._get(db, landing_id)
    except seo_pages.SeoValidationError as exc:  # landing + block errors
        db.rollback()
        _landing_error(exc)
    _done(db, actor, "landing.translate", lp.site, "landing", lp.id, {"locale": locale}, lp=lp)
    return seo_landing.to_admin(db, lp, full=True)


@admin_router.delete("/landing/{landing_id}")
def landing_delete(landing_id: str, db: Session = Depends(get_db), actor: SeoActor = Depends(need("publish"))):
    try:
        lp = seo_landing._get(db, landing_id)
        site, country = lp.site, lp.country
        seo_landing.delete(db, landing_id)
    except seo_pages.SeoValidationError as exc:  # landing + block errors
        _landing_error(exc)
    _done(db, actor, "landing.delete", site, "landing", landing_id, {"country": country})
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
                   actor: SeoActor = Depends(need("redirects"))):
    try:
        row, notes = seo_redirects.save(db, payload.get("site"), payload.get("source"), payload.get("target"),
                                        payload.get("code") or 301, payload.get("locale"), reason="manual",
                                        user_id=actor.user_id, redirect_id=redirect_id)
    except seo_redirects.SeoRedirectError as exc:
        db.rollback()
        _bad_request(exc)
    seo_overview.clear_cache()
    _done(db, actor, "redirect.save", row.site, "redirect", row.source, {"target": row.target, "code": row.code})
    return {"redirect": seo_redirects.to_dict(row), "notes": notes}


@admin_router.delete("/redirects/{redirect_id}")
def redirects_delete(redirect_id: str, db: Session = Depends(get_db), actor: SeoActor = Depends(need("redirects"))):
    row = db.query(models.SeoRedirect).filter(models.SeoRedirect.id == redirect_id).first()
    if row is None or not seo_redirects.delete(db, redirect_id):
        raise HTTPException(status_code=404, detail="Redirect not found")
    _done(db, actor, "redirect.delete", row.site, "redirect", row.source)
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
def media_save(payload: dict = Body(...), db: Session = Depends(get_db), actor: SeoActor = Depends(need("edit"))):
    try:
        row = seo_media.save_texts(db, payload.get("url"), payload, user_id=actor.user_id)
    except seo_pages.SeoValidationError as exc:
        db.rollback()
        _bad_request(exc)
    _done(db, actor, "media.save", None, "image", row.url[:200])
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


# ═══════════════════════════════════════════ Phases 4–6 ════════════════════════
# Workflow settings, versions, audit, previews, roles (app/seo_access.py),
# live score, dashboard and Google integrations (app/seo_analytics.py).
from ... import seo_access, seo_analytics  # noqa: E402


@admin_router.get("/me")
def seo_me(actor: SeoActor = Depends(seo_actor), db: Session = Depends(get_db)):
    """The signed-in user's SEO role and permissions (the admin hides what
    they cannot do; the API enforces it either way)."""
    return {"role_key": actor.role_key, "role_name": actor.role_name, "permissions": sorted(actor.permissions),
            "labels": seo_access.PERMISSIONS, "workflow": seo_landing.workflow_settings(db)}


@admin_router.put("/workflow")
def seo_workflow_save(payload: dict = Body(...), db: Session = Depends(get_db),
                      actor: SeoActor = Depends(need("permissions"))):
    value = seo_landing.save_workflow_settings(db, payload)
    _done(db, actor, "workflow.save", None, "settings", "workflow", value)
    return value


# ── versions / audit ─────────────────────────────────────────────────────────
@admin_router.get("/landing/{landing_id}/versions")
def landing_versions(landing_id: str, db: Session = Depends(get_db)):
    return {"items": seo_history.versions(db, landing_id), "audit": seo_history.audit_list(db, entity_id=landing_id)}


@admin_router.get("/landing/{landing_id}/versions/{number}/diff")
def landing_version_diff(landing_id: str, number: int, against: Optional[int] = None, db: Session = Depends(get_db)):
    try:
        return {"number": number, "against": against, "changes": seo_history.diff(db, landing_id, number, against)}
    except seo_history.HistoryError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@admin_router.post("/landing/{landing_id}/rollback")
def landing_rollback(landing_id: str, payload: dict = Body(...), db: Session = Depends(get_db),
                     actor: SeoActor = Depends(need("rollback"))):
    try:
        lp, notes = seo_history.rollback(db, landing_id, int(payload.get("version") or 0), actor)
    except seo_history.HistoryError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except seo_pages.SeoValidationError as exc:
        db.rollback()
        _landing_error(exc)
    seo_history.audit(db, actor, "landing.rollback", "landing", lp.id, lp.site, {"version": payload.get("version")})
    seo_history.bump(db, lp.site)
    return {**seo_landing.to_admin(db, lp, full=True), "notes": notes}


@admin_router.get("/audit")
def seo_audit(site: Optional[str] = None, entity_id: Optional[str] = None, limit: int = 200, db: Session = Depends(get_db)):
    return {"items": seo_history.audit_list(db, entity_id=entity_id, site=site, limit=limit)}


# ── previews ─────────────────────────────────────────────────────────────────
@admin_router.post("/landing/{landing_id}/preview")
def landing_preview(landing_id: str, payload: dict = Body(...), db: Session = Depends(get_db),
                    actor: SeoActor = Depends(need("preview"))):
    """Signed, expiring link to the page as it is now (drafts included)."""
    try:
        lp = seo_landing._get(db, landing_id)
    except seo_pages.SeoValidationError as exc:
        _landing_error(exc)
    locale = (payload.get("locale") or "en").lower()
    loc = next((x for x in lp.locales if x.locale == locale), None)
    if loc is None:
        raise HTTPException(status_code=404, detail=f"No {locale} version.")
    token, expires = seo_history.preview_token(lp.id, locale)
    seo_history.audit(db, actor, "landing.preview", "landing", lp.id, lp.site, {"locale": locale})
    return {"token": token, "path": loc.path, "locale": locale, "expires_at": expires.isoformat()}


@public_router.get("/landing/preview")
def public_landing_preview(token: str = Query(...), db: Session = Depends(get_db)):
    page = seo_landing.public_preview(db, token)
    if page is None:
        raise HTTPException(status_code=404, detail="This preview link is invalid or has expired.")
    return page


@public_router.get("/version")
def public_version(site: str = Query(...), db: Session = Depends(get_db)):
    """Content version of a site: changes after every SEO publish / change,
    so the websites can drop their cached SEO data at once."""
    return {"site": site, "version": seo_history.current_version(db, site)}


# ── roles ────────────────────────────────────────────────────────────────────
def _access_error(exc: Exception):
    raise HTTPException(status_code=422, detail=str(exc))


@admin_router.get("/roles")
def roles_list(db: Session = Depends(get_db)):
    return {"roles": seo_access.list_roles(db), "permissions": seo_access.PERMISSIONS}


@admin_router.post("/roles", status_code=201)
@admin_router.put("/roles/{key}")
def roles_save(payload: dict = Body(...), key: Optional[str] = None, db: Session = Depends(get_db),
               actor: SeoActor = Depends(need("permissions"))):
    try:
        role = seo_access.save_role(db, payload, key)
    except seo_access.AccessError as exc:
        _access_error(exc)
    _done(db, actor, "role.save", None, "role", role.key, {"permissions": role.permissions})
    return {"key": role.key, "name": role.name, "permissions": role.permissions}


@admin_router.delete("/roles/{key}")
def roles_delete(key: str, db: Session = Depends(get_db), actor: SeoActor = Depends(need("permissions"))):
    try:
        seo_access.delete_role(db, key)
    except seo_access.AccessError as exc:
        _access_error(exc)
    _done(db, actor, "role.delete", None, "role", key)
    return {"deleted": True}


@admin_router.get("/roles/users")
def roles_users(db: Session = Depends(get_db), _actor: SeoActor = Depends(need("permissions"))):
    return {"items": seo_access.users_with_roles(db)}


@admin_router.put("/roles/users/{user_id}")
def roles_assign(user_id: str, payload: dict = Body(...), db: Session = Depends(get_db),
                 actor: SeoActor = Depends(need("permissions"))):
    try:
        seo_access.assign(db, user_id, payload.get("role_key"), by=actor.user_id)
    except seo_access.AccessError as exc:
        _access_error(exc)
    _done(db, actor, "role.assign", None, "user", user_id, {"role": payload.get("role_key")})
    return {"user_id": user_id, "role_key": payload.get("role_key")}


# ── live score, dashboard, analytics ─────────────────────────────────────────
@admin_router.post("/landing/{landing_id}/score-preview")
def landing_score_preview(landing_id: str, payload: dict = Body(...), db: Session = Depends(get_db)):
    """Score of the editor's unsaved texts (nothing is saved)."""
    try:
        return seo_landing.score_preview(db, landing_id, (payload.get("locale") or "en").lower(), payload)
    except seo_pages.SeoValidationError as exc:
        _landing_error(exc)


@admin_router.get("/dashboard")
def seo_dashboard(site: str = Query("trips"), db: Session = Depends(get_db)):
    try:
        data = seo_overview.dashboard(db, site)
    except ValueError as exc:
        _bad_request(exc)
    return {**data, "integrations": seo_analytics.status(site)}


@admin_router.get("/analytics")
def seo_analytics_get(site: str = Query("trips"), days: int = 28, refresh: bool = False, db: Session = Depends(get_db)):
    days = max(7, min(days, 90))
    return {"site": site, "gsc": seo_analytics.gsc_report(db, site, days, refresh),
            "ga4": seo_analytics.ga4_report(db, site, days, refresh)}


@admin_router.post("/landing/{landing_id}/performance-check")
def landing_performance(landing_id: str, payload: dict = Body(...), db: Session = Depends(get_db),
                        actor: SeoActor = Depends(need("edit"))):
    """PageSpeed Insights (mobile) of the published page in one language."""
    from ... import public_urls

    try:
        lp = seo_landing._get(db, landing_id)
    except seo_pages.SeoValidationError as exc:
        _landing_error(exc)
    locale = (payload.get("locale") or "en").lower()
    loc = next((x for x in lp.locales if x.locale == locale), None)
    if loc is None or loc.status != "published" or lp.status != "published":
        raise HTTPException(status_code=422, detail="Only a published language version can be measured.")
    origin = public_urls.trips_site_base() if lp.site == "trips" else seo_overview._site_origin("tours")
    if lp.site == "trips" and locale != "en":
        origin = (os.getenv(f"TRIPS_SITE_URL_{locale.upper()}") or "").strip().rstrip("/") or None
    if not origin:
        raise HTTPException(status_code=422, detail="The website address is not configured (TRIPS_SITE_URL / TOURS_SITE_URL"
                                                    + (f" / TRIPS_SITE_URL_{locale.upper()}" if lp.site == "trips" else "") + ").")
    prefix = f"/{locale}" if lp.site == "tours" and locale != "en" else ""
    try:
        result = seo_analytics.pagespeed(db, lp.site, locale, loc.path, f"{origin}{prefix}{loc.path}")
    except seo_analytics.AnalyticsError as exc:
        db.rollback()
        raise HTTPException(status_code=502, detail=str(exc))
    seo_history.audit(db, actor, "landing.performance", "landing", lp.id, lp.site, {"locale": locale, "score": result.get("score")})
    return result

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

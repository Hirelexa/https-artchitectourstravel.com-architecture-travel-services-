"""Image alt text, caption and title per language — SEO Management Phase 2.

Stored on the media library row of the image (``media_assets``, one row per
uploaded file, see routers/v1/uploads.py) in the JSON columns ``alt``,
``caption`` and ``title`` ({"en": "…", "es": "…"}). An image used on a
website that was not uploaded through the library (Cloudinary, older
uploads) gets a row (kind "image") the first time its texts are saved.

``scan_usage`` lists the images the websites show (Trips and Tours CMS pages,
landing page heroes, trip covers, destination covers) with where they are
used — the admin's Media list and the SEO Overview "missing alt text" check.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from . import models
from .seo_pages import LOCALES, SeoValidationError

TEXT_FIELDS = ("alt", "caption", "title")
_IMAGE = re.compile(r"(\.(jpe?g|png|webp|gif|avif|svg)(\?.*)?$)|/uploads/|res\.cloudinary\.com/", re.I)


def is_image_url(value) -> bool:
    if not isinstance(value, str):
        return False
    v = value.strip()
    return bool(v) and (v.startswith("http") or v.startswith("/uploads/")) and bool(_IMAGE.search(v)) and " " not in v


def _variants(url: str) -> list:
    u = (url or "").strip()
    out = [u]
    if u.startswith("http://"):
        out.append("https://" + u[7:])
    elif u.startswith("https://"):
        out.append("http://" + u[8:])
    return out


def find(db: Session, url: str) -> Optional[models.MediaAsset]:
    return db.query(models.MediaAsset).filter(models.MediaAsset.url.in_(_variants(url))).first()


def texts_of(row: Optional[models.MediaAsset]) -> dict:
    return {f: dict(getattr(row, f) or {}) if row is not None else {} for f in TEXT_FIELDS}


def _clean_map(value) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise SeoValidationError("Texts must be given per language.")
    out = {}
    for loc, text in value.items():
        loc = str(loc).lower()
        if loc not in LOCALES:
            raise SeoValidationError(f"Unknown language '{loc}'.")
        text = str(text or "").strip()
        if len(text) > 500:
            raise SeoValidationError("A text is too long (500 characters max).")
        if text:
            out[loc] = text
    return out


def save_texts(db: Session, url: str, data: dict, user_id: Optional[str] = None) -> models.MediaAsset:
    url = (url or "").strip()
    if not is_image_url(url):
        raise SeoValidationError("Not an image address.")
    row = find(db, url)
    if row is None:
        row = models.MediaAsset(url=url, kind="image", uploaded_by=None)
        db.add(row)
    for f in TEXT_FIELDS:
        if f in data:
            # merge: a language not sent keeps its text; "" removes it
            current = dict(getattr(row, f) or {})
            incoming = data[f] or {}
            if not isinstance(incoming, dict):
                raise SeoValidationError("Texts must be given per language.")
            for loc in list(incoming):
                if not str(incoming[loc] or "").strip():
                    current.pop(str(loc).lower(), None)
            current.update(_clean_map(incoming))
            setattr(row, f, current or None)
    row.texts_updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return row


def alt_for(db: Session, url: Optional[str], locale: str) -> Optional[str]:
    if not url:
        return None
    row = find(db, url)
    return ((row.alt or {}).get(locale) if row is not None else None) or None


# ─────────────────────────────────────────────────────────── usage scan

def _add(usage: dict, url, site: str, where: str) -> None:
    if not is_image_url(url):
        return
    usage.setdefault(url.strip(), []).append({"site": site, "where": where})


def _cms_images(db: Session, usage: dict, site: str, page_model, section_model, item_model) -> None:
    for page in db.query(page_model).all():
        slug = page.slug
        for sec in db.query(section_model).filter(section_model.page_id == page.id).all():
            _add(usage, sec.image_url, site, f"{slug} › {sec.section_key}")
            for value in _media_json_urls(getattr(sec, "media_json", None)):
                _add(usage, value, site, f"{slug} › {sec.section_key}")
            for item in db.query(item_model).filter(item_model.section_id == sec.id).all():
                _add(usage, item.image_url, site, f"{slug} › {sec.section_key} (row)")
                _add(usage, getattr(item, "link_url", None), site, f"{slug} › {sec.section_key} (row picture)")


def _media_json_urls(raw) -> Iterable[str]:
    if not raw or not isinstance(raw, str):
        return []
    return re.findall(r'https?://[^"\s]+', raw)


def scan_usage(db: Session, site: Optional[str] = None) -> dict:
    """{url: [{site, where}, …]} for the images the websites show."""
    usage: dict = {}
    if site in (None, "trips"):
        try:
            _cms_images(db, usage, "trips", models.CmsPage, models.CmsSection, models.CmsSectionItem)
        except Exception:  # noqa: BLE001
            db.rollback()
        try:
            for slug, cover in db.query(models.Trip.slug, models.Trip.cover_image).all():
                _add(usage, cover, "trips", f"trip {slug} (cover)")
        except Exception:  # noqa: BLE001
            db.rollback()
    if site in (None, "tours"):
        try:
            from backend.tours_service.app import models as tm

            _cms_images(db, usage, "tours", tm.CmsPage, tm.CmsSection, tm.CmsSectionItem)
        except Exception:  # noqa: BLE001 — tours tables not available
            db.rollback()
        try:
            for slug, cover in db.query(models.Destination.slug, models.Destination.cover_image).all():
                _add(usage, cover, "tours", f"destination {slug} (cover)")
        except Exception:  # noqa: BLE001
            db.rollback()
    q = db.query(models.SeoLandingPage)
    if site:
        q = q.filter(models.SeoLandingPage.site == site)
    for lp in q.all():
        _add(usage, lp.hero_image, lp.site, f"landing page {lp.page_type} {lp.country} (hero)")
    return usage


def media_list(db: Session, site: Optional[str] = None, missing_locale: Optional[str] = None,
               q: Optional[str] = None, limit: int = 500) -> list:
    usage = scan_usage(db, site)
    # One query for the texts of every library row (http / https variants).
    by_url = {}
    for row in db.query(models.MediaAsset).filter(models.MediaAsset.alt.isnot(None) | models.MediaAsset.caption.isnot(None) | models.MediaAsset.title.isnot(None)).all():
        for v in _variants(row.url):
            by_url[v] = row
    out = []
    for url, where in usage.items():
        if q and q.lower() not in url.lower() and not any(q.lower() in w["where"].lower() for w in where):
            continue
        texts = texts_of(by_url.get(url))
        if missing_locale and texts["alt"].get(missing_locale):
            continue
        out.append({"url": url, "usage": where[:20], "used": len(where), **texts})
    out.sort(key=lambda r: (bool(r["alt"].get("en")), -r["used"], r["url"]))
    return out[:limit]

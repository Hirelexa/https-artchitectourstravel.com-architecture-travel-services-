"""Versions, audit log, previews and cache refresh — SEO Management Phase 5.

* ``snapshot`` after every change of a landing page (seo_landing_versions):
  page fields, language versions (with block texts) and the SEO rows of their
  paths. ``diff`` compares two snapshots field by field; ``rollback`` restores
  one through seo_landing.update (so a slug change of a live page still gets
  its 301) and records a new version.
* ``audit`` — who changed / published what (seo_audit_logs).
* ``bump`` — a per-site content version (site_settings "seo_version"), read by
  the websites through /public/seo/version: when it changes they drop their
  cached SEO data at once instead of waiting for the cache to expire.
* ``preview_token`` / ``read_preview`` — signed, expiring links to a draft
  (HMAC-SHA256 with SECRET_KEY; SEO_PREVIEW_TTL_MINUTES, default 60). The
  websites serve them noindex and never cache them.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from . import models

MAX_VERSIONS = 60
SEO_ROW_FIELDS = ("title", "description", "canonical_url", "robots_index", "robots_follow", "sitemap_include",
                  "og_title", "og_description", "og_image", "twitter_card", "keyword_primary", "keywords_secondary",
                  "keywords_longtail", "status")
LOCALE_FIELDS = ("country_slug", "city_slug", "path", "h1", "intro", "breadcrumb_label", "status",
                 "machine_translated", "blocks")
VERSION_KEY = "seo_version"


class HistoryError(ValueError):
    pass


def _now():
    return datetime.now(timezone.utc)


# ─────────────────────────────────────────────────────────── audit

def audit(db: Session, actor, action: str, entity_type: str, entity_id: Optional[str] = None,
          site: Optional[str] = None, detail: Optional[dict] = None) -> None:
    db.add(models.SeoAuditLog(user_id=getattr(actor, "user_id", None), user_name=getattr(actor, "name", None),
                              action=action, entity_type=entity_type, entity_id=entity_id, site=site,
                              detail=detail or None))
    db.commit()


def audit_list(db: Session, entity_id: Optional[str] = None, site: Optional[str] = None, limit: int = 200) -> list:
    q = db.query(models.SeoAuditLog)
    if entity_id:
        q = q.filter(models.SeoAuditLog.entity_id == entity_id)
    if site:
        q = q.filter(models.SeoAuditLog.site == site)
    return [{"at": r.at.isoformat() if r.at else None, "user": r.user_name, "action": r.action,
             "entity_type": r.entity_type, "entity_id": r.entity_id, "site": r.site, "detail": r.detail}
            for r in q.order_by(models.SeoAuditLog.at.desc()).limit(max(1, min(limit, 1000))).all()]


# ─────────────────────────────────────────────────────────── content version

def _versions(db: Session) -> dict:
    row = db.query(models.SiteSetting).filter(models.SiteSetting.key == VERSION_KEY).first()
    try:
        return json.loads(row.value_json) if row and row.value_json else {}
    except ValueError:
        return {}


def bump(db: Session, site: Optional[str]) -> None:
    """A public change on `site` (None = both): the websites refresh their caches."""
    data = _versions(db)
    stamp = int(time.time() * 1000)
    for s in ([site] if site else ["trips", "tours"]):
        data[s] = max(stamp, int(data.get(s) or 0) + 1)
    row = db.query(models.SiteSetting).filter(models.SiteSetting.key == VERSION_KEY).first()
    if row is None:
        row = models.SiteSetting(key=VERSION_KEY, value_json="{}")
        db.add(row)
    row.value_json = json.dumps(data)
    db.commit()


def current_version(db: Session, site: str) -> int:
    return int(_versions(db).get(site) or 0)


# ─────────────────────────────────────────────────────────── versions

def build_snapshot(db: Session, lp: models.SeoLandingPage) -> dict:
    locales = {}
    for loc in lp.locales:
        entry = {f: getattr(loc, f) for f in LOCALE_FIELDS}
        row = db.query(models.SeoPage).filter(models.SeoPage.site == lp.site, models.SeoPage.path == loc.path,
                                              models.SeoPage.locale == loc.locale).first()
        entry["seo"] = {f: getattr(row, f) for f in SEO_ROW_FIELDS} if row else None
        locales[loc.locale] = entry
    return {"status": lp.status, "hero_image": lp.hero_image, "schema_types": lp.schema_types,
            "mapping": lp.mapping, "blocks": lp.blocks, "locales": locales}


def snapshot(db: Session, lp: models.SeoLandingPage, action: str, actor=None) -> models.SeoLandingVersion:
    last = db.query(models.SeoLandingVersion).filter(models.SeoLandingVersion.landing_id == lp.id) \
        .order_by(models.SeoLandingVersion.number.desc()).first()
    v = models.SeoLandingVersion(landing_id=lp.id, number=(last.number + 1) if last else 1, action=action,
                                 snapshot=json.loads(json.dumps(build_snapshot(db, lp), default=str)),
                                 user_id=getattr(actor, "user_id", None), user_name=getattr(actor, "name", None))
    db.add(v)
    db.commit()
    old = db.query(models.SeoLandingVersion).filter(models.SeoLandingVersion.landing_id == lp.id) \
        .order_by(models.SeoLandingVersion.number.desc()).offset(MAX_VERSIONS).all()
    for o in old:
        db.delete(o)
    if old:
        db.commit()
    return v


def versions(db: Session, landing_id: str) -> list:
    rows = db.query(models.SeoLandingVersion).filter(models.SeoLandingVersion.landing_id == landing_id) \
        .order_by(models.SeoLandingVersion.number.desc()).all()
    return [{"number": r.number, "action": r.action, "user": r.user_name,
             "at": r.created_at.isoformat() if r.created_at else None} for r in rows]


def _version(db: Session, landing_id: str, number: int) -> models.SeoLandingVersion:
    v = db.query(models.SeoLandingVersion).filter(models.SeoLandingVersion.landing_id == landing_id,
                                                  models.SeoLandingVersion.number == number).first()
    if v is None:
        raise HistoryError(f"Version {number} not found.")
    return v


def _flatten(value, prefix="") -> dict:
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            out.update(_flatten(v, f"{prefix}.{k}" if prefix else str(k)))
        return out
    if isinstance(value, list) and value and all(isinstance(x, dict) for x in value):
        out = {}
        for i, v in enumerate(value):
            key = v.get("id") if isinstance(v, dict) and v.get("id") else i
            out.update(_flatten(v, f"{prefix}[{key}]"))
        out[f"{prefix}#order"] = [v.get("id", i) for i, v in enumerate(value)]
        return out
    return {prefix: value}


def diff(db: Session, landing_id: str, number: int, against: Optional[int] = None) -> list:
    """Field changes from version `against` (default: the one before) to `number`."""
    new = _version(db, landing_id, number).snapshot
    if against is None:
        prev = db.query(models.SeoLandingVersion).filter(models.SeoLandingVersion.landing_id == landing_id,
                                                         models.SeoLandingVersion.number < number) \
            .order_by(models.SeoLandingVersion.number.desc()).first()
        old = prev.snapshot if prev else {}
    else:
        old = _version(db, landing_id, against).snapshot
    a, b = _flatten(old), _flatten(new)
    out = []
    for key in sorted(set(a) | set(b)):
        if a.get(key) != b.get(key):
            out.append({"field": key, "before": a.get(key), "after": b.get(key)})
    return out


def rollback(db: Session, landing_id: str, number: int, actor=None) -> tuple:
    """Restore the content of version `number` (the page status is kept).
    Returns (landing, notes)."""
    from . import seo_landing, seo_pages

    lp = seo_landing._get(db, landing_id)
    snap = _version(db, landing_id, number).snapshot
    current = {loc.locale for loc in lp.locales}
    locales = {}
    for code, entry in (snap.get("locales") or {}).items():
        locales[code] = {f: entry.get(f) for f in LOCALE_FIELDS if f != "path"}
    for code in current - set(locales):
        if code != "en":
            locales[code] = None  # added after that version: removed
    data = {"hero_image": snap.get("hero_image"), "schema_types": snap.get("schema_types") or [],
            "mapping": snap.get("mapping"), "blocks": snap.get("blocks"), "locales": locales}
    lp, notes = seo_landing.update(db, landing_id, data, user_id=getattr(actor, "user_id", None))
    paths = {loc.locale: loc.path for loc in lp.locales}
    for code, entry in (snap.get("locales") or {}).items():
        seo = entry.get("seo")
        if seo and code in paths:
            seo_pages.upsert(db, lp.site, paths[code], code, {k: v for k, v in seo.items()})
    if lp.status == "published":
        report = seo_landing.validate(db, lp)
        if report["errors"]:
            notes.append("This live page now has problems: " + " · ".join(report["errors"][:3]))
    snapshot(db, lp, f"rollback to v{number}", actor)
    return lp, notes


# ─────────────────────────────────────────────────────────── previews

def _secret() -> bytes:
    from .config import settings

    return (os.getenv("SEO_PREVIEW_SECRET") or settings.SECRET_KEY or "").encode()


def _ttl_minutes() -> int:
    try:
        return max(5, min(int(os.getenv("SEO_PREVIEW_TTL_MINUTES") or 60), 7 * 24 * 60))
    except ValueError:
        return 60


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def preview_token(landing_id: str, locale: str, now: Optional[float] = None) -> tuple:
    exp = int((now or time.time()) + _ttl_minutes() * 60)
    body = f"{landing_id}:{locale}:{exp}"
    sig = hmac.new(_secret(), body.encode(), hashlib.sha256).digest()
    return f"{_b64(body.encode())}.{_b64(sig)}", datetime.fromtimestamp(exp, timezone.utc)


def read_preview(token: str, now: Optional[float] = None) -> Optional[tuple]:
    """(landing_id, locale) of a valid, unexpired token, else None."""
    try:
        body_b64, sig_b64 = (token or "").split(".", 1)
        pad = lambda s: s + "=" * (-len(s) % 4)  # noqa: E731
        body = base64.urlsafe_b64decode(pad(body_b64)).decode()
        sig = base64.urlsafe_b64decode(pad(sig_b64))
    except (ValueError, UnicodeDecodeError):
        return None
    if not hmac.compare_digest(sig, hmac.new(_secret(), body.encode(), hashlib.sha256).digest()):
        return None
    try:
        landing_id, locale, exp = body.rsplit(":", 2)
        if int(exp) < (now or time.time()):
            return None
    except ValueError:
        return None
    return landing_id, locale

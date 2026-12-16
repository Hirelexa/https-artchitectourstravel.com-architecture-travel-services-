"""SEO Management, Phase 1 — per-page metadata of the Trips and Tours sites.

One ``seo_pages`` row per (site, path, locale) holds what the public page puts
in its <head>: meta title / description, canonical, robots index / follow,
Open Graph title / description / image, social card type, breadcrumb label,
sitemap inclusion and schema types. Empty fields keep the page's built-in
value (each website has defaults per page type). Keywords are editorial only:
stored, never published.

The websites read ``GET /api/v1/public/seo/pages?site=…&locale=…`` (published
rows only); the admin edits through ``/api/v1/admin/seo/…``.

Replaces the Phase-0 stores, imported once by ``import_legacy`` (idempotent,
marker ``site_settings.seo_imports``):
  * Trips — CMS page ``seo``, sections ``path:/…`` (title, description,
    image, keywords, ``{"noindex": true}``) in ENG / ESP / FRA;
  * Tours — section ``seo`` of every city page ``destination-<slug>`` (title,
    description, internal keywords) in ENG / ESP / FRA / PORT / CAT.
The old entries are left in place; ``rollback_legacy`` deletes the imported
rows (source = "legacy") and the marker.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import unquote, urlsplit

from sqlalchemy.orm import Session

from . import models

SITES = ("trips", "tours")
LOCALES = ("en", "es", "fr", "pt", "ca")
CMS_LANG = {"en": "ENG", "es": "ESP", "fr": "FRA", "pt": "PORT", "ca": "CAT"}
LANG_FROM_CMS = {v: k for k, v in CMS_LANG.items()}
STATUSES = ("draft", "review", "published", "archived")
TWITTER_CARDS = ("summary", "summary_large_image")
PAGE_TYPES = ("static", "trip", "tour", "city", "country", "region", "page", "post")
SCHEMA_TYPES = (
    "WebPage", "TouristDestination", "BreadcrumbList", "TouristTrip", "ItemList",
    "FAQPage", "Organization", "Article", "VideoObject",
)

# Length advisories (characters) — shown as warnings, never blocking.
TITLE_RANGE = (30, 60)
DESCRIPTION_RANGE = (70, 160)

TEXT_FIELDS = (
    "title", "description", "canonical_url", "og_title", "og_description", "og_image",
    "twitter_card", "breadcrumb_label", "keyword_primary", "page_type", "entity_id",
)
BOOL_FIELDS = ("robots_index", "robots_follow", "sitemap_include")
LIST_FIELDS = ("keywords_secondary", "keywords_longtail", "schema_types")
SETTINGS_KEY = "seo"
IMPORT_MARKER_KEY = "seo_imports"
LEGACY_IMPORT = "phase1-legacy-seo"


class SeoValidationError(ValueError):
    pass


# ─────────────────────────────────────────────────────────── paths

def normalise_path(path: Optional[str]) -> str:
    """Site path → stored key (same rule as the websites' normaliseSeoPath):
    no query / hash, decoded, lower case, single slashes, leading slash, no
    trailing slash ("/Trips/?x=1" → "/trips"). A full URL keeps its path."""
    p = (path or "/").strip()
    if re.match(r"^https?://", p, re.I):
        p = urlsplit(p).path or "/"
    p = re.split(r"[?#]", p, maxsplit=1)[0] or "/"
    try:
        p = unquote(p)
    except Exception:  # noqa: BLE001
        pass
    p = re.sub(r"/{2,}", "/", p.lower())
    if not p.startswith("/"):
        p = "/" + p
    if len(p) > 1:
        p = p.rstrip("/") or "/"
    return p


def _check_site(site: str) -> str:
    site = (site or "").strip().lower()
    if site not in SITES:
        raise SeoValidationError(f"Unknown site '{site}' (trips or tours).")
    return site


def _check_locale(locale: str) -> str:
    loc = (locale or "").strip().lower()
    loc = LANG_FROM_CMS.get(loc.upper(), loc)
    if loc not in LOCALES:
        raise SeoValidationError(f"Unknown language '{locale}' (en, es, fr, pt or ca).")
    return loc


# ─────────────────────────────────────────────────────────── validation

def _clean_list(value) -> Optional[list]:
    if value is None:
        return None
    if isinstance(value, str):
        value = [v for v in re.split(r"[,\n]", value)]
    out = []
    for v in value or []:
        v = str(v or "").strip()
        if v and v.lower() not in [x.lower() for x in out]:
            out.append(v[:200])
    return out or None


def validate(data: dict) -> tuple[dict, list]:
    """Cleaned field values + advisory warnings. Raises SeoValidationError on
    a blocking problem (invalid canonical, unknown card / status / schema)."""
    clean: dict = {}
    warnings: list = []
    for f in TEXT_FIELDS:
        if f in data:
            v = data[f]
            clean[f] = (str(v).strip() or None) if v is not None else None
    for f in BOOL_FIELDS:
        if f in data:
            v = data[f]
            clean[f] = None if v is None else bool(v)
    for f in LIST_FIELDS:
        if f in data:
            clean[f] = _clean_list(data[f])
    if "status" in data:
        status = str(data["status"] or "").strip().lower() or "published"
        if status not in STATUSES:
            raise SeoValidationError(f"Unknown status '{status}'.")
        clean["status"] = status

    canonical = clean.get("canonical_url")
    if canonical:
        parts = urlsplit(canonical)
        if parts.scheme not in ("http", "https") or not parts.netloc or " " in canonical:
            raise SeoValidationError("The canonical URL must be a full address (https://…).")
    card = clean.get("twitter_card")
    if card and card not in TWITTER_CARDS:
        raise SeoValidationError("Social card type must be 'summary' or 'summary_large_image'.")
    ptype = clean.get("page_type")
    if ptype and ptype not in PAGE_TYPES:
        raise SeoValidationError(f"Unknown page type '{ptype}'.")
    for st in clean.get("schema_types") or []:
        if st not in SCHEMA_TYPES:
            raise SeoValidationError(f"Unknown schema type '{st}'.")
    og_image = clean.get("og_image")
    if og_image and not (og_image.startswith("/") or re.match(r"^https?://", og_image)):
        raise SeoValidationError("The social image must be an uploaded image or a full address.")

    title = clean.get("title")
    if title and not (TITLE_RANGE[0] <= len(title) <= TITLE_RANGE[1]):
        warnings.append(f"Meta title is {len(title)} characters (recommended {TITLE_RANGE[0]}–{TITLE_RANGE[1]}).")
    desc = clean.get("description")
    if desc and not (DESCRIPTION_RANGE[0] <= len(desc) <= DESCRIPTION_RANGE[1]):
        warnings.append(f"Meta description is {len(desc)} characters (recommended {DESCRIPTION_RANGE[0]}–{DESCRIPTION_RANGE[1]}).")
    if clean.get("robots_index") is False and clean.get("sitemap_include") is True:
        raise SeoValidationError("A page marked noindex cannot be included in the sitemap.")
    return clean, warnings


# ─────────────────────────────────────────────────────────── read / write

def to_admin(row: models.SeoPage) -> dict:
    return {
        "id": row.id, "site": row.site, "path": row.path, "locale": row.locale,
        "page_type": row.page_type, "entity_id": row.entity_id,
        **{f: getattr(row, f) for f in TEXT_FIELDS if f not in ("page_type", "entity_id")},
        **{f: getattr(row, f) for f in BOOL_FIELDS},
        **{f: getattr(row, f) for f in LIST_FIELDS},
        "status": row.status, "source": row.source, "updated_by": row.updated_by,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def to_public(row: models.SeoPage) -> dict:
    """What a website needs for the <head>: published, never the keywords."""
    out = {
        "title": row.title, "description": row.description, "canonical": row.canonical_url,
        "robotsIndex": row.robots_index, "robotsFollow": row.robots_follow,
        "ogTitle": row.og_title, "ogDescription": row.og_description, "ogImage": row.og_image,
        "twitterCard": row.twitter_card, "breadcrumbLabel": row.breadcrumb_label,
        "sitemapInclude": row.sitemap_include, "schemaTypes": row.schema_types,
        "updatedAt": row.updated_at.isoformat() if row.updated_at else None,
    }
    return {k: v for k, v in out.items() if v not in (None, "", [])}


def get_rows(db: Session, site: str, path: str) -> dict:
    site = _check_site(site)
    path = normalise_path(path)
    rows = db.query(models.SeoPage).filter(models.SeoPage.site == site, models.SeoPage.path == path).all()
    return {r.locale: r for r in rows}


def upsert(db: Session, site: str, path: str, locale: str, data: dict, user_id: Optional[str] = None,
           source: str = "admin") -> tuple[models.SeoPage, list]:
    site, locale, path = _check_site(site), _check_locale(locale), normalise_path(path)
    clean, warnings = validate(data)
    row = (
        db.query(models.SeoPage)
        .filter(models.SeoPage.site == site, models.SeoPage.path == path, models.SeoPage.locale == locale)
        .first()
    )
    if row is None:
        row = models.SeoPage(site=site, path=path, locale=locale, status="published", source=source)
        db.add(row)
    for k, v in clean.items():
        setattr(row, k, v)
    # A noindex page leaves the sitemap even when it was explicitly included.
    if row.robots_index is False and row.sitemap_include:
        row.sitemap_include = None
    row.updated_by = user_id
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return row, warnings


def delete(db: Session, site: str, path: str, locale: Optional[str] = None) -> int:
    q = db.query(models.SeoPage).filter(models.SeoPage.site == _check_site(site),
                                        models.SeoPage.path == normalise_path(path))
    if locale:
        q = q.filter(models.SeoPage.locale == _check_locale(locale))
    n = q.delete(synchronize_session=False)
    db.commit()
    return n


def public_map(db: Session, site: str, locale: str) -> dict:
    site, locale = _check_site(site), _check_locale(locale)
    rows = (
        db.query(models.SeoPage)
        .filter(models.SeoPage.site == site, models.SeoPage.locale == locale, models.SeoPage.status == "published")
        .all()
    )
    out = {}
    for r in rows:
        data = to_public(r)
        if data:
            out[r.path] = data
    return out


def list_rows(db: Session, site: Optional[str] = None, locale: Optional[str] = None, q: Optional[str] = None,
              limit: int = 500) -> list:
    query = db.query(models.SeoPage)
    if site:
        query = query.filter(models.SeoPage.site == _check_site(site))
    if locale:
        query = query.filter(models.SeoPage.locale == _check_locale(locale))
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.filter(models.SeoPage.path.ilike(like) | models.SeoPage.title.ilike(like))
    return [to_admin(r) for r in query.order_by(models.SeoPage.site, models.SeoPage.path, models.SeoPage.locale).limit(limit)]


# ─────────────────────────────────────────────────────────── robots settings

DEFAULT_SETTINGS = {site: {"robotsExtra": ""} for site in SITES}
_ROBOTS_LINE = re.compile(r"^\s*(#.*|(user-agent|allow|disallow|crawl-delay|sitemap|host)\s*:.*)?\s*$", re.I)


def _setting_row(db: Session, key: str):
    return db.query(models.SiteSetting).filter(models.SiteSetting.key == key).first()


def get_settings(db: Session) -> dict:
    row = _setting_row(db, SETTINGS_KEY)
    stored = {}
    if row and row.value_json:
        try:
            stored = json.loads(row.value_json) or {}
        except ValueError:
            stored = {}
    return {site: {**DEFAULT_SETTINGS[site], **(stored.get(site) or {})} for site in SITES}


def set_settings(db: Session, value: dict) -> dict:
    current = get_settings(db)
    for site in SITES:
        if site not in (value or {}):
            continue
        extra = str((value[site] or {}).get("robotsExtra") or "").replace("\r\n", "\n").strip()
        if len(extra) > 4000:
            raise SeoValidationError("The extra robots.txt rules are too long (4000 characters max).")
        bad = [ln for ln in extra.split("\n") if not _ROBOTS_LINE.match(ln)]
        if bad:
            raise SeoValidationError(f"Not a robots.txt rule: {bad[0][:80]}")
        current[site]["robotsExtra"] = extra
    row = _setting_row(db, SETTINGS_KEY)
    if row is None:
        row = models.SiteSetting(key=SETTINGS_KEY, value_json="{}")
        db.add(row)
    row.value_json = json.dumps(current, ensure_ascii=False)
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    return current


# ─────────────────────────────────────────────────────────── legacy import

def _markers(db: Session) -> dict:
    row = _setting_row(db, IMPORT_MARKER_KEY)
    try:
        return json.loads(row.value_json) if row and row.value_json else {}
    except ValueError:
        return {}


def _set_markers(db: Session, markers: dict) -> None:
    row = _setting_row(db, IMPORT_MARKER_KEY)
    if row is None:
        row = models.SiteSetting(key=IMPORT_MARKER_KEY, value_json="{}")
        db.add(row)
    row.value_json = json.dumps(markers, ensure_ascii=False)
    row.updated_at = datetime.now(timezone.utc)


def _legacy_row(db: Session, site: str, path: str, locale: str, data: dict, stats: dict) -> None:
    if not any(v not in (None, "", []) for v in data.values()):
        return
    exists = (
        db.query(models.SeoPage)
        .filter(models.SeoPage.site == site, models.SeoPage.path == path, models.SeoPage.locale == locale)
        .first()
    )
    if exists is not None:
        stats["kept"] += 1
        return
    clean, _ = validate(data)
    db.add(models.SeoPage(site=site, path=path, locale=locale, status="published", source="legacy", **clean))
    stats["imported"] += 1


def _keywords(text) -> Optional[list]:
    return _clean_list(text) if isinstance(text, str) and text.strip() else None


def _trips_legacy(db: Session, stats: dict) -> None:
    page = db.query(models.CmsPage).filter(models.CmsPage.slug == "seo").first()
    if page is None:
        return
    for sec in db.query(models.CmsSection).filter(models.CmsSection.page_id == page.id).all():
        if not (sec.section_key or "").startswith("path:"):
            continue
        path = normalise_path(sec.section_key[len("path:"):])
        try:
            noindex = bool(json.loads(sec.media_json or "{}").get("noindex"))
        except (ValueError, AttributeError):
            noindex = False
        rows = {
            t.language: t for t in db.query(models.CmsSectionTranslation)
            .filter(models.CmsSectionTranslation.section_id == sec.id).all()
        }
        for cms_lang, locale in LANG_FROM_CMS.items():
            if locale not in ("en", "es", "fr"):
                continue
            t = rows.get(cms_lang)
            if t is None and cms_lang != "ENG":
                continue
            src = t or sec
            data = {
                "title": getattr(src, "title", None), "description": getattr(src, "subtitle", None),
                "og_image": getattr(src, "image_url", None) or (sec.image_url if cms_lang == "ENG" else None),
                "keywords_secondary": _keywords(getattr(src, "body", None)),
            }
            if noindex:
                data["robots_index"] = False
            _legacy_row(db, "trips", path, locale, data, stats)


def _tours_legacy(db: Session, stats: dict) -> None:
    try:
        from backend.tours_service.app import models as tm
    except Exception:  # noqa: BLE001 — tours service not available (tests / partial installs)
        return
    try:
        pages = db.query(tm.CmsPage).filter(tm.CmsPage.slug.like("destination-%")).all()
    except Exception:  # noqa: BLE001 — tours tables missing
        db.rollback()
        return
    for page in pages:
        city = page.slug[len("destination-"):]
        if not city:
            continue
        sec = db.query(tm.CmsSection).filter(tm.CmsSection.page_id == page.id, tm.CmsSection.section_key == "seo").first()
        if sec is None:
            continue
        rows = {t.language: t for t in db.query(tm.CmsSectionTranslation).filter(tm.CmsSectionTranslation.section_id == sec.id).all()}
        for cms_lang, locale in LANG_FROM_CMS.items():
            t = rows.get(cms_lang)
            src = t if t is not None else (sec if cms_lang == "ENG" else None)
            if src is None:
                continue
            _legacy_row(db, "tours", normalise_path(f"/destinations/{city}"), locale, {
                "title": src.title, "description": src.subtitle,
                "keywords_secondary": _keywords(src.body), "page_type": "city",
            }, stats)


def import_legacy(db: Session, force: bool = False) -> dict:
    """Copy the Phase-0 SEO entries into seo_pages once (idempotent)."""
    stats = {"imported": 0, "kept": 0, "skipped": False}
    markers = _markers(db)
    if LEGACY_IMPORT in markers and not force:
        stats["skipped"] = True
        return stats
    _trips_legacy(db, stats)
    db.commit()  # the Tours step may roll back (tables missing): keep the Trips rows
    _tours_legacy(db, stats)
    markers[LEGACY_IMPORT] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **{k: stats[k] for k in ("imported", "kept")}}
    _set_markers(db, markers)
    db.commit()
    return stats


def rollback_legacy(db: Session) -> int:
    """Undo import_legacy: delete the imported rows and the marker (admin edits stay)."""
    n = db.query(models.SeoPage).filter(models.SeoPage.source == "legacy").delete(synchronize_session=False)
    markers = _markers(db)
    markers.pop(LEGACY_IMPORT, None)
    _set_markers(db, markers)
    db.commit()
    return n


PHASE2_DDL = [
    # Image texts per language on the media library rows (app/seo_media.py).
    "ALTER TABLE we_travel.media_assets ADD COLUMN IF NOT EXISTS alt JSON",
    "ALTER TABLE we_travel.media_assets ADD COLUMN IF NOT EXISTS caption JSON",
    "ALTER TABLE we_travel.media_assets ADD COLUMN IF NOT EXISTS title JSON",
    "ALTER TABLE we_travel.media_assets ADD COLUMN IF NOT EXISTS texts_updated_at TIMESTAMP WITH TIME ZONE",
]
PHASE3_DDL = [
    # Landing page content blocks (app/seo_blocks.py).
    "ALTER TABLE we_travel.seo_landing_pages ADD COLUMN IF NOT EXISTS blocks JSON",
    "ALTER TABLE we_travel.seo_landing_locales ADD COLUMN IF NOT EXISTS blocks JSON",
]
PHASE5_DDL = [
    # Workflow columns (the new tables come from create_all).
    "ALTER TABLE we_travel.seo_landing_pages ADD COLUMN IF NOT EXISTS submitted_by VARCHAR",
    "ALTER TABLE we_travel.seo_landing_pages ADD COLUMN IF NOT EXISTS submitted_at TIMESTAMP WITH TIME ZONE",
    "ALTER TABLE we_travel.seo_landing_pages ADD COLUMN IF NOT EXISTS approved_by VARCHAR",
    "ALTER TABLE we_travel.seo_landing_pages ADD COLUMN IF NOT EXISTS approved_at TIMESTAMP WITH TIME ZONE",
    "ALTER TABLE we_travel.seo_landing_pages ADD COLUMN IF NOT EXISTS review_comment TEXT",
]


def run_startup_import() -> None:
    """Start-up hook (root main.py / app.py): never raises.
    Phase 1: import the old SEO entries. Phase 2: media text columns (the new
    tables come from create_all) and the Trips redirects imported into
    seo_redirects. Each step is idempotent."""
    from sqlalchemy import text

    from .db_config import SessionLocal, engine

    for stmt in PHASE2_DDL + PHASE3_DDL + PHASE5_DDL:
        try:
            with engine.begin() as conn:
                conn.execute(text(stmt))
        except Exception as exc:  # noqa: BLE001 — e.g. SQLite in tests
            print(f"[Warning] SEO Phase 2 migration step skipped: {stmt[:70]} -> {str(exc).splitlines()[0] if str(exc) else exc}")
    db = SessionLocal()
    try:
        stats = import_legacy(db)
        if not stats["skipped"]:
            print(f"SEO Phase 1: imported legacy SEO entries: {stats}")
        from .seo_redirects import import_cms_redirects

        stats = import_cms_redirects(db)
        if not stats["skipped"]:
            print(f"SEO Phase 2: imported Trips redirects: {stats}")
        from .seo_access import seed_roles

        seed_roles(db)  # Phase 5: the spec's four roles (never overwrites edits)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        print(f"[Warning] SEO legacy import failed: {exc}")
    finally:
        db.close()

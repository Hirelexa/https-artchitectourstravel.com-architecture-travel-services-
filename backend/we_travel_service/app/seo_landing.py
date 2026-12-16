"""City and country landing pages — SEO Management Phase 2.

A landing page belongs to one site (trips | tours) and is either
  * a city page   — one row of ``destinations`` (the city master both websites
    use): path /destinations/<country-slug>/<city-slug>
  * a country page — a country of the destinations: /destinations/<country-slug>
Each language version (SeoLandingLocale) has its own slugs, H1, intro,
breadcrumb label and status; its <head> metadata is the seo_pages row of its
path (app/seo_pages.py) and the hero image's alt text is on the media library
row (app/seo_media.py).

Publishing (``publish``) runs the blocking checks of ``validate``; the page
status is draft / review / published / archived and each language is draft or
published. Only published pages × published languages are public.

When a published language's path changes, its metadata moves to the new path
and a 301 old → new is stored (app/seo_redirects.py). Publishing a Tours city
page redirects the old flat /destinations/<city> URL to it.

``score`` is an internal readiness score (spec §10) — not a Google ranking.
It has no minimum word count: it rewards original text, not length.

Phase 3: the page is an ordered list of content blocks (app/seo_blocks.py,
``blocks`` on the page, texts per language on each language version) and the
trips / tours it shows follow the destination link plus a manual ``mapping``
({pinned, excluded}).
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from . import models, seo_blocks, seo_media, seo_pages, seo_redirects
from .utils.rich_text import sanitize_rich_html
from .seo_pages import LOCALES, SITES, SeoValidationError

PAGE_TYPES = ("city", "country")
STATUSES = ("draft", "review", "published", "archived")
LOCALE_STATUSES = ("draft", "published")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DEFAULT_SCHEMA = {"city": ["WebPage", "BreadcrumbList", "TouristDestination", "ItemList"],
                  "country": ["WebPage", "BreadcrumbList", "ItemList"]}
# Trips: one deployment per language (EN / ES / FR); Tours: one site, five languages.
SITE_LOCALES = {"trips": ("en", "es", "fr"), "tours": ("en", "es", "fr", "pt", "ca")}
# Trips region hubs already answer /destinations/<region> (grid-journey src/lib/regions.ts).
TRIPS_REGION_SLUGS = {"european-architecture", "mediterranean-european-architecture", "america",
                      "asia-and-oceania", "africa-and-middle-east"}
LOCALE_FIELDS = ("country_slug", "city_slug", "h1", "intro", "breadcrumb_label", "status")
# Never on a website (the websites filter the rest; the page intersects with them).
TRIP_HIDDEN_STATUSES = ("DRAFT", "draft", "ARCHIVED", "archived", "CANCELLED", "DEACTIVATED")


class LandingError(SeoValidationError):
    pass


class LandingConflict(LandingError):
    pass


def slugify(text: Optional[str]) -> str:
    v = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", v).strip("-")


def build_path(country_slug: str, city_slug: Optional[str]) -> str:
    return f"/destinations/{country_slug}" + (f"/{city_slug}" if city_slug else "")


def _default_h1(site: str, page_type: str, name: str) -> str:
    return f"Architecture {'tours in' if site == 'tours' else 'trips to'} {name}"


def _now():
    return datetime.now(timezone.utc)


def _get(db: Session, landing_id: str) -> models.SeoLandingPage:
    lp = db.query(models.SeoLandingPage).filter(models.SeoLandingPage.id == landing_id).first()
    if lp is None:
        raise LandingError("Landing page not found.")
    return lp


def _destination(db: Session, lp: models.SeoLandingPage) -> Optional[models.Destination]:
    if not lp.destination_id:
        return None
    return db.query(models.Destination).filter(models.Destination.id == lp.destination_id).first()


def _locales(lp: models.SeoLandingPage) -> dict:
    return {loc.locale: loc for loc in lp.locales}


def _is_tours_destination(dest: models.Destination) -> bool:
    return (dest.destination_type or "tours") in ("tours", "both")


def tours_city_slugs(db: Session) -> dict:
    """Tours destination id → (public slug, database slug). Mirrors the Tours
    site's withPublicSlugs (architectural-canvas src/lib/destinations/slug.ts):
    the slug of the name when no other Tours destination has that name or that
    database slug, else the database slug."""
    rows = [d for d in db.query(models.Destination).all() if _is_tours_destination(d) and d.slug]
    counts: dict = {}
    for d in rows:
        base = slugify(d.name)
        if base:
            counts[base] = counts.get(base, 0) + 1
    db_slugs = {d.slug for d in rows}
    out = {}
    for d in rows:
        base = slugify(d.name)
        unique = base and counts.get(base) == 1 and (base == d.slug or base not in db_slugs)
        out[d.id] = ((base if unique else d.slug), d.slug)
    return out


def city_slug_for(db: Session, site: str, dest: models.Destination) -> str:
    if site == "tours":
        pub = tours_city_slugs(db).get(dest.id)
        if pub:
            return pub[0]
    return dest.slug or slugify(dest.name)


def _reserved(db: Session, site: str, path: str) -> Optional[str]:
    """Why `path` cannot be a landing page of `site` (it is another page), or None."""
    parts = path.strip("/").split("/")
    if len(parts) != 2:  # /destinations/<country>/<city>: nothing else lives there
        return None
    if site == "trips" and parts[1] in TRIPS_REGION_SLUGS:
        return f"{path} is a region page of the Trips site."
    if site == "tours":
        for public, database in tours_city_slugs(db).values():
            if parts[1] in (public, database):
                return f"{path} is a city page of the Tours site."
    return None


# ─────────────────────────────────────────────────────────── create / update

def create(db: Session, site: str, page_type: str, destination_id: Optional[str] = None,
           country: Optional[str] = None, user_id: Optional[str] = None) -> models.SeoLandingPage:
    site = (site or "").strip().lower()
    if site not in SITES:
        raise LandingError(f"Unknown site '{site}'.")
    if page_type not in PAGE_TYPES:
        raise LandingError("The page type must be city or country.")
    dest = None
    if page_type == "city":
        dest = db.query(models.Destination).filter(models.Destination.id == destination_id).first()
        if dest is None:
            raise LandingError("Choose a city from the destinations list.")
        country = dest.country
    country = (country or "").strip()
    if not country:
        raise LandingError("Choose a country.")
    if page_type == "country":
        known = {(c or "").strip().lower() for (c,) in db.query(models.Destination.country).distinct()}
        if country.lower() not in known:
            raise LandingError(f"'{country}' is not a country of the destinations list.")
    dup = db.query(models.SeoLandingPage).filter(
        models.SeoLandingPage.site == site, models.SeoLandingPage.page_type == page_type,
        models.SeoLandingPage.country == country,
        (models.SeoLandingPage.destination_id == dest.id) if dest else models.SeoLandingPage.destination_id.is_(None),
    ).first()
    if dup is not None:
        raise LandingConflict(f"This {page_type} already has a {site} landing page.")
    lp = models.SeoLandingPage(site=site, page_type=page_type, destination_id=dest.id if dest else None,
                               country=country, status="draft", schema_types=list(DEFAULT_SCHEMA[page_type]),
                               hero_image=(dest.cover_image if dest else None), updated_by=user_id)
    db.add(lp)
    db.flush()
    country_slug = slugify(country)
    city_slug = city_slug_for(db, site, dest) if dest else None
    path = build_path(country_slug, city_slug)
    if _reserved(db, site, path):  # e.g. Singapore the city vs the country
        country_slug = f"{country_slug}-country"
        path = build_path(country_slug, city_slug)
    _ensure_free_path(db, site, "en", path, None)
    db.add(models.SeoLandingLocale(
        landing_id=lp.id, site=site, locale="en", country_slug=country_slug, city_slug=city_slug, path=path,
        h1=_default_h1(site, page_type, dest.name if dest else country),
        breadcrumb_label=(dest.name if dest else country), status="draft",
    ))
    db.commit()
    db.refresh(lp)
    return lp


def _ensure_free_path(db: Session, site: str, locale: str, path: str, own_locale_id: Optional[str]) -> None:
    clash = db.query(models.SeoLandingLocale).filter(
        models.SeoLandingLocale.site == site, models.SeoLandingLocale.locale == locale,
        models.SeoLandingLocale.path == path,
    ).first()
    if clash is not None and clash.id != own_locale_id:
        raise LandingConflict(f"{path} is already used by another {site} landing page in this language.")
    why = _reserved(db, site, path)
    if why:
        raise LandingConflict(why + " Choose another slug.")


def _move_metadata(db: Session, site: str, locale: str, old_path: str, new_path: str) -> None:
    row = db.query(models.SeoPage).filter(models.SeoPage.site == site, models.SeoPage.path == old_path,
                                          models.SeoPage.locale == locale).first()
    if row is None:
        return
    taken = db.query(models.SeoPage).filter(models.SeoPage.site == site, models.SeoPage.path == new_path,
                                            models.SeoPage.locale == locale).first()
    if taken is None:
        row.path = new_path


def update(db: Session, landing_id: str, data: dict, user_id: Optional[str] = None) -> tuple:
    """Update page fields and language versions. Returns (landing, notes)."""
    lp = _get(db, landing_id)
    notes = []
    if "hero_image" in data:
        img = (data["hero_image"] or "").strip() or None
        if img and not seo_media.is_image_url(img):
            raise LandingError("The hero image must be an uploaded image.")
        lp.hero_image = img
    if "schema_types" in data:
        types = [t for t in (data["schema_types"] or []) if t]
        for t in types:
            if t not in seo_pages.SCHEMA_TYPES:
                raise LandingError(f"Unknown schema type '{t}'.")
        lp.schema_types = types
    if "mapping" in data:
        lp.mapping = seo_blocks.clean_mapping(db, lp, data["mapping"])
    if "blocks" in data:
        lp.blocks = seo_blocks.clean_blocks(lp, data["blocks"])
    blocks = seo_blocks.blocks_of(lp)
    existing = _locales(lp)
    going_live = set()
    for loc, values in (data.get("locales") or {}).items():
        loc = (loc or "").lower()
        if loc not in SITE_LOCALES[lp.site]:
            raise LandingError(f"Unknown language '{loc}'.")
        if values is None:  # remove this language version
            if loc == "en":
                raise LandingError("The English version cannot be removed.")
            if loc in existing:
                db.delete(existing[loc])
            continue
        row = existing.get(loc)
        en = existing.get("en")
        country_slug = (values.get("country_slug") if "country_slug" in values else (row.country_slug if row else (en.country_slug if en else slugify(lp.country)))) or ""
        city_slug = values.get("city_slug") if "city_slug" in values else (row.city_slug if row else (en.city_slug if en else None))
        country_slug = country_slug.strip().lower()
        city_slug = (city_slug or "").strip().lower() or None
        if not SLUG_RE.match(country_slug):
            raise LandingError(f"Country slug '{country_slug}': lower-case letters, digits and hyphens only.")
        if lp.page_type == "city":
            if not city_slug or not SLUG_RE.match(city_slug):
                raise LandingError(f"City slug '{city_slug or ''}': lower-case letters, digits and hyphens only.")
        else:
            city_slug = None
        path = build_path(country_slug, city_slug)
        _ensure_free_path(db, lp.site, loc, path, row.id if row else None)
        if row is None:
            row = models.SeoLandingLocale(landing_id=lp.id, site=lp.site, locale=loc, country_slug=country_slug,
                                          city_slug=city_slug, path=path, status="draft")
            db.add(row)
            existing[loc] = row
        old_path = row.path
        live = lp.status == "published" and row.status == "published"
        row.country_slug, row.city_slug, row.path = country_slug, city_slug, path
        for f in ("h1", "intro", "breadcrumb_label"):
            if f in values:
                v = values[f]
                if f == "intro":
                    v = sanitize_rich_html(v)
                row.__setattr__(f, (str(v).strip() or None) if v is not None else None)
        if "blocks" in values:
            row.blocks = seo_blocks.clean_content(blocks, values["blocks"]) or None
        if "status" in values:
            st = values["status"] or "draft"
            if st not in LOCALE_STATUSES:
                raise LandingError(f"Unknown language status '{st}'.")
            if st == "published" and row.status != "published":
                going_live.add(loc)
            row.status = st
        if "machine_translated" in values:
            row.machine_translated = bool(values["machine_translated"])
        row.updated_at = _now()
        if old_path and old_path != path:
            _move_metadata(db, lp.site, loc, old_path, path)
            if live:
                db.flush()
                # The page lives at `path` now: no redirect may lead away from it.
                seo_redirects.drop_source(db, lp.site, path, loc)
                seo_redirects.save(db, lp.site, old_path, path, 301, loc, reason="slug-change", user_id=user_id)
                notes.append(f"{old_path} now redirects (301) to {path} ({loc}).")
    lp.updated_by = user_id
    lp.updated_at = _now()
    if lp.status == "published" and going_live:
        # A language added to a live page goes live at once: it must pass the
        # publish checks (machine translation reviewed, SEO texts, alt…).
        db.flush()
        report = validate(db, lp, only=going_live)
        lang_errors = [e for e in report["errors"] if any(e.startswith(f"[{c}]") for c in going_live)]
        if lang_errors:
            db.rollback()
            raise LandingError("Cannot publish this language yet: " + " · ".join(lang_errors))
    db.commit()
    db.refresh(lp)
    return lp, notes


# ─────────────────────────────────────────────────────────── validation / score

def _seo_row(db: Session, site: str, path: str, locale: str) -> Optional[models.SeoPage]:
    return db.query(models.SeoPage).filter(models.SeoPage.site == site, models.SeoPage.path == path,
                                           models.SeoPage.locale == locale).first()


def trip_type_of(trip: models.Trip) -> str:
    """trip_metadata.tripType: trip | tour | both ('' = both), as the websites read it."""
    import json

    try:
        meta = json.loads(trip.trip_metadata) if isinstance(trip.trip_metadata, str) else (trip.trip_metadata or {})
    except (TypeError, ValueError):
        meta = {}
    if str((meta or {}).get("visibility") or "").lower() == "private":
        return "private"
    return str((meta or {}).get("tripType") or "").lower() or "both"


def site_trip_type(site: str) -> str:
    return "trip" if site == "trips" else "tour"


def mapped_trip_slugs(db: Session, lp: models.SeoLandingPage) -> list:
    """Public trips (Trips site) / tours (Tours site) of the city or country,
    through the trip's destination link (Phase 3 adds pinned / excluded)."""
    q = db.query(models.Trip).filter(models.Trip.slug.isnot(None))
    if lp.page_type == "city":
        q = q.filter(models.Trip.destination_id == lp.destination_id)
    else:
        q = q.join(models.Destination, models.Trip.destination_id == models.Destination.id) \
            .filter(models.Destination.country == lp.country)
    try:
        with seo_blocks.savepoint(db):
            rows = q.filter(models.Trip.status.notin_(TRIP_HIDDEN_STATUSES)).all()
    except Exception:  # noqa: BLE001
        return []
    want = site_trip_type(lp.site)
    auto = [t.slug for t in rows if trip_type_of(t) in ("both", want)]
    mapping = lp.mapping or {}
    excluded = set(mapping.get("excluded") or [])
    pinned = [s for s in mapping.get("pinned") or [] if s not in excluded]
    if pinned:
        # Pinned trips must still be public: same filter as the automatic list.
        public = {t.slug for t in db.query(models.Trip).filter(models.Trip.slug.in_(pinned),
                                                               models.Trip.status.notin_(TRIP_HIDDEN_STATUSES)).all()
                  if trip_type_of(t) in ("both", want)}
        pinned = [s for s in pinned if s in public]
    return pinned + [s for s in auto if s not in excluded and s not in pinned]


def auto_trip_slugs(db: Session, lp: models.SeoLandingPage) -> list:
    """The automatic list only (destination link), for the Mapping tab."""
    saved, lp.mapping = lp.mapping, None
    try:
        return mapped_trip_slugs(db, lp)
    finally:
        lp.mapping = saved


def _mapped_trip_count(db: Session, lp: models.SeoLandingPage) -> int:
    return len(mapped_trip_slugs(db, lp))


def _country_city_pages(db: Session, lp: models.SeoLandingPage) -> int:
    return db.query(models.SeoLandingPage).filter(
        models.SeoLandingPage.site == lp.site, models.SeoLandingPage.page_type == "city",
        models.SeoLandingPage.country == lp.country, models.SeoLandingPage.status == "published").count()


def _mobile_ok(db: Session, lp: models.SeoLandingPage, loc) -> bool:
    if loc is None:
        return False
    row = db.query(models.SeoPerformanceMetric).filter(
        models.SeoPerformanceMetric.site == lp.site, models.SeoPerformanceMetric.source == "psi",
        models.SeoPerformanceMetric.key == f"{loc.locale}:{loc.path}").first()
    return bool(row and (row.data or {}).get("score") is not None and row.data["score"] >= 70)


def score(db: Session, lp: models.SeoLandingPage, locale: str = "en", seo_override: Optional[dict] = None) -> dict:
    """Internal readiness score (spec §10), 0–100 — not a Google ranking."""
    loc = _locales(lp).get(locale)
    seo = _seo_row(db, lp.site, loc.path, locale) if loc else None
    if seo_override is not None:
        from types import SimpleNamespace

        base = {f: getattr(seo, f, None) for f in ("title", "description", "canonical_url", "robots_index", "sitemap_include")}
        seo = SimpleNamespace(**{**base, **{k: v for k, v in seo_override.items() if k in base}})
    intro = (loc.intro or "") if loc else ""
    others = db.query(models.SeoLandingLocale).filter(models.SeoLandingLocale.site == lp.site,
                                                      models.SeoLandingLocale.locale == locale,
                                                      models.SeoLandingLocale.landing_id != lp.id).all()
    h1 = (loc.h1 or "").strip().lower() if loc else ""
    links = (_mapped_trip_count(db, lp) if lp.page_type == "city" else _country_city_pages(db, lp)) \
        or len(re.findall(r'href="/', intro))
    # Original content: text written for this page, none of it copied from
    # another landing page. No minimum length (Phase 3 rule).
    mine = seo_blocks.own_texts(loc) if loc else []
    theirs = {t for o in others for t in seo_blocks.own_texts(o)}
    original = bool(mine) and not any(t in theirs for t in mine)
    items = [
        ("meta_title", "Meta title configured", 10, bool(seo and seo.title)),
        ("meta_description", "Meta description configured", 10, bool(seo and seo.description)),
        ("unique_h1", "Unique H1 heading", 10, bool(h1) and not any((o.h1 or "").strip().lower() == h1 for o in others)),
        ("original_content", "Original content written for this page (not copied from another page)", 15, original),
        ("image_alt", "Hero image with alt text", 10, bool(lp.hero_image and seo_media.alt_for(db, lp.hero_image, locale))),
        ("internal_links", "Internal links (trips / city pages / links in the text)", 10, links > 0),
        ("canonical", "Canonical URL", 10, not (seo and seo.canonical_url) or seo.canonical_url.startswith("http")),
        ("structured_data", "Structured data selected", 10, bool(lp.schema_types)),
        ("indexing", "Indexing configuration", 5, not (seo and (seo.robots_index is False or seo.sitemap_include is False))),
        ("mobile_performance", "Mobile performance (PageSpeed Insights score 70+, Publish tab)", 10,
         _mobile_ok(db, lp, loc)),
    ]
    total = sum(points for _, _, points, ok in items if ok)
    return {"locale": locale, "total": total, "max": 100,
            "items": [{"key": k, "label": label, "points": points, "ok": ok} for k, label, points, ok in items]}


def validate(db: Session, lp: models.SeoLandingPage, only: Optional[set] = None) -> dict:
    """Blocking errors and warnings for publishing (per published language;
    `only` = just these languages)."""
    errors, warnings = [], []
    locs = _locales(lp)
    if "en" not in locs:
        errors.append("The English version is missing.")
    published = [loc for loc in locs.values() if loc.status == "published" and (only is None or loc.locale in only)]
    if not published:
        errors.append("No language is marked to publish.")
        # Still show what the English version lacks, so the editor sees it all at once.
        published = [locs["en"]] if "en" in locs else []
    for loc in published:
        tag = f"[{loc.locale}]"
        if not (loc.h1 or "").strip():
            errors.append(f"{tag} H1 heading is missing.")
        else:
            clash = db.query(models.SeoLandingLocale).filter(
                models.SeoLandingLocale.site == lp.site, models.SeoLandingLocale.locale == loc.locale,
                models.SeoLandingLocale.landing_id != lp.id, models.SeoLandingLocale.h1 == loc.h1).first()
            if clash is not None:
                errors.append(f"{tag} Another landing page has the same H1.")
        if not re.sub(r"<[^>]+>|&nbsp;|\s", "", loc.intro or ""):
            errors.append(f"{tag} The introduction is missing.")
        seo = _seo_row(db, lp.site, loc.path, loc.locale)
        if not (seo and seo.title):
            errors.append(f"{tag} Meta title is missing (SEO tab).")
        if not (seo and seo.description):
            errors.append(f"{tag} Meta description is missing (SEO tab).")
        if seo and seo.status != "published":
            errors.append(f"{tag} The SEO texts are a draft (machine translation): review and save them (SEO tab).")
        if seo and seo.canonical_url:
            twin = db.query(models.SeoPage).filter(models.SeoPage.site == lp.site, models.SeoPage.canonical_url == seo.canonical_url,
                                                   models.SeoPage.id != seo.id).first()
            if twin is not None:
                errors.append(f"{tag} Another page ({twin.path}, {twin.locale}) uses the same canonical URL.")
        if seo and seo.robots_index is False and seo.sitemap_include:
            errors.append(f"{tag} noindex together with sitemap inclusion.")
        if not lp.hero_image:
            errors.append(f"{tag} Hero image is missing (Media tab).")
        elif not seo_media.alt_for(db, lp.hero_image, loc.locale):
            errors.append(f"{tag} The hero image has no alt text in this language (Media tab).")
        final, hops, looped = seo_redirects.final_target(db, lp.site, loc.locale, loc.path)
        if hops:
            errors.append(f"{tag} {loc.path} is redirected to {final}: remove that redirect first (URL Redirects).")
        if loc.machine_translated:
            errors.append(f"{tag} Machine-translated: review the texts, then 'Mark as reviewed' (Content tab).")
    block_errors, block_warnings = seo_blocks.validate(db, lp, published)
    return {"errors": errors + block_errors, "warnings": warnings + block_warnings}


# ─────────────────────────────────────────────────────────── status

def _landing_redirect_sources(db: Session, lp: models.SeoLandingPage) -> list:
    """Tours city pages: the old flat /destinations/<city> URL of each published language."""
    dest = _destination(db, lp)
    if lp.site != "tours" or lp.page_type != "city" or dest is None or not dest.slug:
        return []
    slugs = tours_city_slugs(db).get(dest.id) or (dest.slug, dest.slug)
    sources = [f"/destinations/{s}" for s in dict.fromkeys(slugs)]
    return [(loc.locale, src, loc.path) for loc in lp.locales if loc.status == "published" for src in sources]


def set_status(db: Session, landing_id: str, status: str, user_id: Optional[str] = None) -> tuple:
    lp = _get(db, landing_id)
    if status not in STATUSES:
        raise LandingError(f"Unknown status '{status}'.")
    notes = []
    if status == "published":
        report = validate(db, lp)
        if report["errors"]:
            raise LandingError("Cannot publish: " + " · ".join(report["errors"]))
        lp.published_at = lp.published_at or _now()
        for loc in lp.locales:
            if loc.status == "published":
                seo_redirects.drop_source(db, lp.site, loc.path, loc.locale)
        for loc_code, source, target in _landing_redirect_sources(db, lp):
            seo_redirects.save(db, lp.site, source, target, 301, loc_code, reason="landing-page", user_id=user_id)
            notes.append(f"{source} now redirects (301) to {target} ({loc_code}).")
    if status in ("draft", "archived"):
        lp.approved_by = lp.approved_at = None
    if lp.status == "published" and status != "published":
        # Unpublished: the old flat city URLs work again.
        for loc_code, source, _target in _landing_redirect_sources(db, lp):
            db.query(models.SeoRedirect).filter(
                models.SeoRedirect.site == lp.site, models.SeoRedirect.source == source,
                models.SeoRedirect.locale == loc_code, models.SeoRedirect.reason == "landing-page").delete(synchronize_session=False)
            notes.append(f"{source} no longer redirects ({loc_code}).")
    lp.status = status
    lp.updated_by = user_id
    lp.updated_at = _now()
    db.commit()
    db.refresh(lp)
    return lp, notes


def delete(db: Session, landing_id: str) -> None:
    lp = _get(db, landing_id)
    if lp.status == "published":
        raise LandingError("Unpublish the page before deleting it.")
    db.delete(lp)
    db.commit()


# ─────────────────────────────────────────────────────────── workflow (Phase 5)
WORKFLOW_KEY = "seo_workflow"


def workflow_settings(db: Session) -> dict:
    import json

    row = db.query(models.SiteSetting).filter(models.SiteSetting.key == WORKFLOW_KEY).first()
    try:
        data = json.loads(row.value_json) if row and row.value_json else {}
    except ValueError:
        data = {}
    return {"requireReview": bool(data.get("requireReview", False))}


def save_workflow_settings(db: Session, data: dict) -> dict:
    import json

    value = {"requireReview": bool((data or {}).get("requireReview"))}
    row = db.query(models.SiteSetting).filter(models.SiteSetting.key == WORKFLOW_KEY).first()
    if row is None:
        row = models.SiteSetting(key=WORKFLOW_KEY, value_json="{}")
        db.add(row)
    row.value_json = json.dumps(value)
    db.commit()
    return value


def submit(db: Session, landing_id: str, user_id: Optional[str] = None) -> models.SeoLandingPage:
    """Draft → automated validation → Review."""
    lp = _get(db, landing_id)
    if lp.status not in ("draft",):
        raise LandingError("Only a draft can be submitted for review.")
    report = validate(db, lp)
    if report["errors"]:
        raise LandingError("Cannot submit: " + " · ".join(report["errors"]))
    lp.status, lp.submitted_by, lp.submitted_at = "review", user_id, _now()
    lp.approved_by = lp.approved_at = None
    lp.review_comment = None
    lp.updated_at = _now()
    db.commit()
    db.refresh(lp)
    return lp


def approve(db: Session, landing_id: str, user_id: Optional[str] = None) -> models.SeoLandingPage:
    lp = _get(db, landing_id)
    if lp.status != "review":
        raise LandingError("Only a page in review can be approved.")
    report = validate(db, lp)
    if report["errors"]:
        raise LandingError("Cannot approve: " + " · ".join(report["errors"]))
    lp.approved_by, lp.approved_at = user_id, _now()
    db.commit()
    db.refresh(lp)
    return lp


def return_for_correction(db: Session, landing_id: str, comment: str, user_id: Optional[str] = None) -> models.SeoLandingPage:
    lp = _get(db, landing_id)
    comment = (comment or "").strip()
    if lp.status != "review":
        raise LandingError("Only a page in review can be returned for correction.")
    if not comment:
        raise LandingError("Say what needs correcting (comment).")
    lp.status, lp.review_comment = "draft", comment[:2000]
    lp.approved_by = lp.approved_at = None
    lp.updated_by, lp.updated_at = user_id, _now()
    db.commit()
    db.refresh(lp)
    return lp


def publish(db: Session, landing_id: str, user_id: Optional[str] = None) -> tuple:
    lp = _get(db, landing_id)
    if workflow_settings(db)["requireReview"] and not (lp.status == "review" and lp.approved_at):
        raise LandingError("Review is required before publishing: submit the page and have it approved first.")
    return set_status(db, landing_id, "published", user_id=user_id)


# ─────────────────────────────────────────────────────────── score preview (Phase 6)

def score_preview(db: Session, landing_id: str, locale: str, data: dict) -> dict:
    """Score of unsaved edits (the editor's live score): applied in memory,
    never saved."""
    lp = _get(db, landing_id)
    try:
        with db.no_autoflush:
            loc = _locales(lp).get(locale)
            if loc is None:
                raise LandingError(f"No {locale} version.")
            values = (data or {}).get("texts") or {}  # {h1, intro, blocks} of this language
            for f in ("h1", "intro"):
                if f in values:
                    setattr(loc, f, values[f])
            if "blocks" in values:
                loc.blocks = values["blocks"]
            return score(db, lp, locale, seo_override=(data or {}).get("seo"))
    finally:
        db.rollback()


# ─────────────────────────────────────────────────────────── translate

def translate_locale(db: Session, landing_id: str, locale: str, user_id: Optional[str] = None) -> models.SeoLandingLocale:
    """New language version machine-translated from English: always a draft,
    flagged for review (Phase 4 rule: never published unreviewed)."""
    from .cms_json_translation import translate_cms_text

    lp = _get(db, landing_id)
    if locale not in SITE_LOCALES[lp.site] or locale == "en":
        raise LandingError(f"Unknown language '{locale}'.")
    locs = _locales(lp)
    en = locs.get("en")
    if en is None:
        raise LandingError("The English version is missing.")
    target = seo_pages.CMS_LANG[locale]
    row = locs.get(locale)
    if row is None:
        # Phase 4: the new language gets its own slugs (translated names),
        # the English ones when the translation is taken or unusable.
        dest = _destination(db, lp)
        country_slug = slugify(translate_cms_text(lp.country, target)) or en.country_slug
        city_slug = (slugify(translate_cms_text(dest.name, target)) or en.city_slug) if (dest and en.city_slug) else en.city_slug
        path = build_path(country_slug, city_slug)
        try:
            _ensure_free_path(db, lp.site, locale, path, None)
        except LandingConflict:
            country_slug, city_slug, path = en.country_slug, en.city_slug, en.path
            _ensure_free_path(db, lp.site, locale, path, None)
        row = models.SeoLandingLocale(landing_id=lp.id, site=lp.site, locale=locale, country_slug=country_slug,
                                      city_slug=city_slug, path=path, status="draft")
        db.add(row)
    row.h1 = translate_cms_text(en.h1, target) if en.h1 else row.h1
    row.intro = translate_cms_text(en.intro, target) if en.intro else row.intro
    row.breadcrumb_label = translate_cms_text(en.breadcrumb_label, target) if en.breadcrumb_label else row.breadcrumb_label
    # Block texts: translated; images, links and videos kept.
    blocks = {}
    for bid, entry in (en.blocks or {}).items():
        out = {}
        for k, v in entry.items():
            if k == "items":
                out["items"] = [{ik: (translate_cms_text(iv, target) if ik in ("title", "subtitle", "body") else iv)
                                 for ik, iv in it.items()} for it in v]
            else:
                out[k] = translate_cms_text(v, target) if k in ("title", "subtitle", "body", "cta_label") else v
        blocks[bid] = out
    row.blocks = blocks or row.blocks
    row.machine_translated = True
    row.status = "draft"
    row.updated_at = _now()
    db.flush()
    # SEO texts of the new language: a machine-translated draft (never public
    # until reviewed and saved in the SEO tab). A reviewed row is kept.
    en_seo = _seo_row(db, lp.site, en.path, "en")
    own = _seo_row(db, lp.site, row.path, locale)
    if en_seo is not None and (own is None or own.status != "published"):
        texts = {f: translate_cms_text(getattr(en_seo, f), target) for f in ("title", "description", "og_title", "og_description")
                 if getattr(en_seo, f)}
        seo_pages.upsert(db, lp.site, row.path, locale, {**texts, "status": "draft", "robots_index": en_seo.robots_index,
                                                          "robots_follow": en_seo.robots_follow,
                                                          "sitemap_include": en_seo.sitemap_include}, user_id=user_id)
    db.commit()
    db.refresh(row)
    return row


# ─────────────────────────────────────────────────────────── views

def _locale_dict(loc: models.SeoLandingLocale) -> dict:
    return {f: getattr(loc, f) for f in ("locale", "country_slug", "city_slug", "path", "h1", "intro",
                                          "breadcrumb_label", "status", "machine_translated")} | {
        "blocks": loc.blocks or {},
        "updated_at": loc.updated_at.isoformat() if loc.updated_at else None}


def _iso(value) -> Optional[str]:
    return value.isoformat() if value else None


def _user_name(db: Session, user_id: Optional[str]) -> Optional[str]:
    if not user_id:
        return None
    try:
        with seo_blocks.savepoint(db):
            u = db.query(models.User).filter(models.User.id == user_id).first()
    except Exception:  # noqa: BLE001 — no users table (tests)
        return user_id
    return (u.full_name or u.email) if u else user_id


def to_admin(db: Session, lp: models.SeoLandingPage, full: bool = False) -> dict:
    dest = _destination(db, lp)
    out = {
        "id": lp.id, "site": lp.site, "page_type": lp.page_type, "country": lp.country, "status": lp.status,
        "destination": {"id": dest.id, "slug": dest.slug, "name": dest.name} if dest else None,
        "hero_image": lp.hero_image, "schema_types": lp.schema_types or [], "mapping": lp.mapping,
        "published_at": lp.published_at.isoformat() if lp.published_at else None,
        "updated_at": lp.updated_at.isoformat() if lp.updated_at else None,
        "workflow": {"submitted_by": _user_name(db, lp.submitted_by), "submitted_at": _iso(lp.submitted_at),
                     "approved_by": _user_name(db, lp.approved_by), "approved_at": _iso(lp.approved_at),
                     "review_comment": lp.review_comment},
        "locales": {loc.locale: _locale_dict(loc) for loc in lp.locales},
        "score": score(db, lp, "en"),
    }
    if full:
        out["validation"] = validate(db, lp)
        out["scores"] = {loc.locale: score(db, lp, loc.locale) for loc in lp.locales}
        out["hero"] = seo_media.texts_of(seo_media.find(db, lp.hero_image)) if lp.hero_image else None
        out["mapped_trips"] = _mapped_trip_count(db, lp)
        out["blocks"] = seo_blocks.blocks_of(lp)
        out["blocks_default"] = not lp.blocks
        out["block_types"] = seo_blocks.available_types(lp.site, lp.page_type)
        out["city_sections"] = seo_blocks.CITY_SECTIONS if lp.site == "tours" and lp.page_type == "city" else {}
        out["mapping"] = lp.mapping or {"pinned": [], "excluded": []}
        out["auto_trips"] = auto_trip_slugs(db, lp)
        out["trips"] = mapped_trip_slugs(db, lp)
    return out


def list_pages(db: Session, site: Optional[str] = None, page_type: Optional[str] = None,
               country: Optional[str] = None, locale: Optional[str] = None, status: Optional[str] = None,
               q: Optional[str] = None) -> list:
    query = db.query(models.SeoLandingPage)
    if site:
        query = query.filter(models.SeoLandingPage.site == site)
    if page_type:
        query = query.filter(models.SeoLandingPage.page_type == page_type)
    if country:
        query = query.filter(models.SeoLandingPage.country == country)
    if status:
        query = query.filter(models.SeoLandingPage.status == status)
    out = []
    for lp in query.order_by(models.SeoLandingPage.country, models.SeoLandingPage.page_type).all():
        if locale and locale not in {loc.locale for loc in lp.locales}:
            continue
        row = to_admin(db, lp)
        name = (row["destination"] or {}).get("name") or lp.country
        if q and q.lower() not in f"{name} {lp.country}".lower() and not any(q.lower() in (loc["path"] or "") for loc in row["locales"].values()):
            continue
        out.append(row)
    return out


def _public_locale(lp, loc, db, locale, full: bool = True) -> dict:
    """Public view of one language version; `full` adds the trips and the
    resolved blocks (the page itself — the list endpoint stays light)."""
    dest = _destination(db, lp)
    alternates = {other.locale: other.path for other in lp.locales if other.status == "published"}
    out = {
        "id": lp.id, "site": lp.site, "page_type": lp.page_type, "country": lp.country,
        "path": loc.path, "locale": locale, "h1": loc.h1, "intro": loc.intro,
        "breadcrumb_label": loc.breadcrumb_label or (dest.name if dest else lp.country),
        "country_slug": loc.country_slug, "city_slug": loc.city_slug,
        "city": {"id": dest.id, "slug": dest.slug, "name": dest.name} if dest else None,
        "hero_image": lp.hero_image, "hero_alt": seo_media.alt_for(db, lp.hero_image, locale),
        "schema_types": lp.schema_types or [], "alternates": alternates,
        "updated_at": max(filter(None, [lp.updated_at, loc.updated_at])).isoformat() if (lp.updated_at or loc.updated_at) else None,
    }
    if full:
        out["trip_slugs"] = mapped_trip_slugs(db, lp)
        out["blocks"] = seo_blocks.public_blocks(db, lp, loc, out["trip_slugs"])
    return out


def public_get(db: Session, site: str, locale: str, path: str) -> Optional[dict]:
    path = seo_pages.normalise_path(path)
    loc = db.query(models.SeoLandingLocale).filter(
        models.SeoLandingLocale.site == site, models.SeoLandingLocale.locale == locale,
        models.SeoLandingLocale.path == path, models.SeoLandingLocale.status == "published").first()
    if loc is None or loc.landing.status != "published":
        return None
    return _public_locale(loc.landing, loc, db, locale)


def public_alternate(db: Session, site: str, locale: str, path: str) -> Optional[str]:
    """`path` is a published landing page in another language: its path in
    `locale` (the language switcher keeps the path; each language has its own
    slugs), or None."""
    path = seo_pages.normalise_path(path)
    rows = db.query(models.SeoLandingLocale).filter(
        models.SeoLandingLocale.site == site, models.SeoLandingLocale.path == path,
        models.SeoLandingLocale.status == "published").all()
    for row in rows:
        if row.landing.status != "published":
            continue
        own = next((x for x in row.landing.locales if x.locale == locale and x.status == "published"), None)
        if own is not None and own.path != path:
            return own.path
    return None


def public_preview(db: Session, token: str) -> Optional[dict]:
    """A draft (any status) through a signed, expiring preview link."""
    from .seo_history import read_preview

    found = read_preview(token)
    if not found:
        return None
    landing_id, locale = found
    lp = db.query(models.SeoLandingPage).filter(models.SeoLandingPage.id == landing_id).first()
    loc = _locales(lp).get(locale) if lp else None
    if loc is None:
        return None
    page = _public_locale(lp, loc, db, locale)
    page["alternates"] = {}  # a preview never advertises other URLs
    page["preview"] = True
    return page


def public_list(db: Session, site: str, locale: str) -> list:
    rows = db.query(models.SeoLandingLocale).filter(
        models.SeoLandingLocale.site == site, models.SeoLandingLocale.locale == locale,
        models.SeoLandingLocale.status == "published").all()
    return [_public_locale(r.landing, r, db, locale, full=False) for r in rows if r.landing.status == "published"]

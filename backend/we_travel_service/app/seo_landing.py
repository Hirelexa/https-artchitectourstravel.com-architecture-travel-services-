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
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from . import models, seo_media, seo_pages, seo_redirects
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
        lp.mapping = data["mapping"] or None
    existing = _locales(lp)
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
                row.__setattr__(f, (str(v).strip() or None) if v is not None else None)
        if "status" in values:
            st = values["status"] or "draft"
            if st not in LOCALE_STATUSES:
                raise LandingError(f"Unknown language status '{st}'.")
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
        rows = q.filter(models.Trip.status.notin_(TRIP_HIDDEN_STATUSES)).all()
    except Exception:  # noqa: BLE001
        db.rollback()
        return []
    want = site_trip_type(lp.site)
    return [t.slug for t in rows if trip_type_of(t) in ("both", want)]


def _mapped_trip_count(db: Session, lp: models.SeoLandingPage) -> int:
    return len(mapped_trip_slugs(db, lp))


def _country_city_pages(db: Session, lp: models.SeoLandingPage) -> int:
    return db.query(models.SeoLandingPage).filter(
        models.SeoLandingPage.site == lp.site, models.SeoLandingPage.page_type == "city",
        models.SeoLandingPage.country == lp.country, models.SeoLandingPage.status == "published").count()


def score(db: Session, lp: models.SeoLandingPage, locale: str = "en") -> dict:
    """Internal readiness score (spec §10), 0–100 — not a Google ranking."""
    loc = _locales(lp).get(locale)
    seo = _seo_row(db, lp.site, loc.path, locale) if loc else None
    intro = (loc.intro or "") if loc else ""
    plain = re.sub(r"<[^>]+>", " ", intro)
    others = db.query(models.SeoLandingLocale).filter(models.SeoLandingLocale.site == lp.site,
                                                      models.SeoLandingLocale.locale == locale,
                                                      models.SeoLandingLocale.landing_id != lp.id).all()
    h1 = (loc.h1 or "").strip().lower() if loc else ""
    links = (_mapped_trip_count(db, lp) if lp.page_type == "city" else _country_city_pages(db, lp)) \
        or len(re.findall(r'href="/', intro))
    items = [
        ("meta_title", "Meta title configured", 10, bool(seo and seo.title)),
        ("meta_description", "Meta description configured", 10, bool(seo and seo.description)),
        ("unique_h1", "Unique H1 heading", 10, bool(h1) and not any((o.h1 or "").strip().lower() == h1 for o in others)),
        ("original_content", "Original city-specific content (300+ characters, not copied from another page)", 15,
         len(plain.strip()) >= 300 and not any((o.intro or "").strip() == intro.strip() for o in others if o.intro)),
        ("image_alt", "Hero image with alt text", 10, bool(lp.hero_image and seo_media.alt_for(db, lp.hero_image, locale))),
        ("internal_links", "Internal links (trips / city pages / links in the text)", 10, links > 0),
        ("canonical", "Canonical URL", 10, not (seo and seo.canonical_url) or seo.canonical_url.startswith("http")),
        ("structured_data", "Structured data selected", 10, bool(lp.schema_types)),
        ("indexing", "Indexing configuration", 5, not (seo and (seo.robots_index is False or seo.sitemap_include is False))),
        ("mobile_performance", "Mobile and performance checks (measured in Phase 6)", 10, False),
    ]
    total = sum(points for _, _, points, ok in items if ok)
    return {"locale": locale, "total": total, "max": 100,
            "items": [{"key": k, "label": label, "points": points, "ok": ok} for k, label, points, ok in items]}


def validate(db: Session, lp: models.SeoLandingPage) -> dict:
    """Blocking errors and warnings for publishing (per published language)."""
    errors, warnings = [], []
    locs = _locales(lp)
    if "en" not in locs:
        errors.append("The English version is missing.")
    published = [loc for loc in locs.values() if loc.status == "published"]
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
        if not (loc.intro or "").strip():
            errors.append(f"{tag} The introduction is missing.")
        elif len(re.sub(r"<[^>]+>", " ", loc.intro).strip()) < 300:
            warnings.append(f"{tag} The introduction is short (under 300 characters).")
        seo = _seo_row(db, lp.site, loc.path, loc.locale)
        if not (seo and seo.title):
            errors.append(f"{tag} Meta title is missing (SEO tab).")
        if not (seo and seo.description):
            errors.append(f"{tag} Meta description is missing (SEO tab).")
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
            warnings.append(f"{tag} Machine-translated: check the texts before publishing.")
    return {"errors": errors, "warnings": warnings}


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
    elif lp.status == "published":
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
        path = en.path
        _ensure_free_path(db, lp.site, locale, path, None)
        row = models.SeoLandingLocale(landing_id=lp.id, site=lp.site, locale=locale, country_slug=en.country_slug,
                                      city_slug=en.city_slug, path=path, status="draft")
        db.add(row)
    row.h1 = translate_cms_text(en.h1, target) if en.h1 else row.h1
    row.intro = translate_cms_text(en.intro, target) if en.intro else row.intro
    row.breadcrumb_label = translate_cms_text(en.breadcrumb_label, target) if en.breadcrumb_label else row.breadcrumb_label
    row.machine_translated = True
    row.status = "draft"
    row.updated_at = _now()
    db.commit()
    db.refresh(row)
    return row


# ─────────────────────────────────────────────────────────── views

def _locale_dict(loc: models.SeoLandingLocale) -> dict:
    return {f: getattr(loc, f) for f in ("locale", "country_slug", "city_slug", "path", "h1", "intro",
                                          "breadcrumb_label", "status", "machine_translated")} | {
        "updated_at": loc.updated_at.isoformat() if loc.updated_at else None}


def to_admin(db: Session, lp: models.SeoLandingPage, full: bool = False) -> dict:
    dest = _destination(db, lp)
    out = {
        "id": lp.id, "site": lp.site, "page_type": lp.page_type, "country": lp.country, "status": lp.status,
        "destination": {"id": dest.id, "slug": dest.slug, "name": dest.name} if dest else None,
        "hero_image": lp.hero_image, "schema_types": lp.schema_types or [], "mapping": lp.mapping,
        "published_at": lp.published_at.isoformat() if lp.published_at else None,
        "updated_at": lp.updated_at.isoformat() if lp.updated_at else None,
        "locales": {loc.locale: _locale_dict(loc) for loc in lp.locales},
        "score": score(db, lp, "en"),
    }
    if full:
        out["validation"] = validate(db, lp)
        out["scores"] = {loc.locale: score(db, lp, loc.locale) for loc in lp.locales}
        out["hero"] = seo_media.texts_of(seo_media.find(db, lp.hero_image)) if lp.hero_image else None
        out["mapped_trips"] = _mapped_trip_count(db, lp)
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


def _public_locale(lp, loc, db, locale) -> dict:
    dest = _destination(db, lp)
    alternates = {other.locale: other.path for other in lp.locales if other.status == "published"}
    return {
        "id": lp.id, "site": lp.site, "page_type": lp.page_type, "country": lp.country,
        "path": loc.path, "locale": locale, "h1": loc.h1, "intro": loc.intro,
        "breadcrumb_label": loc.breadcrumb_label or (dest.name if dest else lp.country),
        "country_slug": loc.country_slug, "city_slug": loc.city_slug,
        "city": {"id": dest.id, "slug": dest.slug, "name": dest.name} if dest else None,
        "hero_image": lp.hero_image, "hero_alt": seo_media.alt_for(db, lp.hero_image, locale),
        "schema_types": lp.schema_types or [], "alternates": alternates,
        "trip_slugs": mapped_trip_slugs(db, lp),
        "updated_at": max(filter(None, [lp.updated_at, loc.updated_at])).isoformat() if (lp.updated_at or loc.updated_at) else None,
    }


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


def public_list(db: Session, site: str, locale: str) -> list:
    rows = db.query(models.SeoLandingLocale).filter(
        models.SeoLandingLocale.site == site, models.SeoLandingLocale.locale == locale,
        models.SeoLandingLocale.status == "published").all()
    return [_public_locale(r.landing, r, db, locale) for r in rows if r.landing.status == "published"]

"""Landing page content blocks — SEO Management Phase 3.

A landing page (app/seo_landing.py) is an ordered list of blocks:

  seo_landing_pages.blocks   [{id, type, visible, heading_level, layout, binding}]
                             NULL = the default list of its site and type
  seo_landing_locales.blocks {block_id: {title, subtitle, body, image, video_url,
                             cta_label, cta_url, items: [{title, subtitle, body,
                             image, link}]}} — the texts of that language

Block types (TYPES): the mandatory hero / breadcrumbs / intro (checked at
publish), own-content blocks (text, landmarks, local experts, gallery, video,
FAQ, enquiry call to action) and data blocks filled from the database:
featured trips / tours (the page's mapping: automatic from the destination
link + pinned / excluded by hand), upcoming trips (open departures still
bookable: the 90-day rule of app/booking_window.py), nearby destinations
(other published landing pages), testimonials (verified reviews only) and, on
Tours city pages, related articles and the city page's own sections
(Admin → Content → City Pages: read live, never copied).

``public_blocks`` resolves the list for one published language: hidden and
empty blocks are left out, data blocks carry their data.
"""
from __future__ import annotations

import re
import uuid
from contextlib import contextmanager
from typing import Optional

from sqlalchemy.orm import Session

from . import models, seo_media
from .seo_pages import SeoValidationError
from .utils.rich_text import sanitize_rich_html

TYPES = {
    "breadcrumbs": {"label": "Breadcrumbs", "group": "required"},
    "hero": {"label": "Hero (image and title)", "group": "required", "fields": ("subtitle",)},
    "intro": {"label": "Introduction (H1 and text from Content)", "group": "required"},
    "rich_text": {"label": "Text section", "group": "content", "fields": ("title", "body", "image"),
                  "variants": ("custom", "heritage", "best_time", "travel_info", "events")},
    "landmarks": {"label": "Landmarks", "group": "content", "fields": ("title", "body"),
                  "items": ("title", "body", "image", "link"), "item_required": "title"},
    "experts": {"label": "Local experts / architects", "group": "content", "fields": ("title", "body"),
                "items": ("title", "subtitle", "body", "image", "link"), "item_required": "title"},
    "gallery": {"label": "Image gallery", "group": "content", "fields": ("title",),
                "items": ("image", "title"), "item_required": "image"},
    "video": {"label": "Video", "group": "content", "fields": ("title", "body", "video_url")},
    "faq": {"label": "FAQ", "group": "content", "fields": ("title",), "items": ("title", "body"),
            "item_required": "title"},
    # No texts = the website's built-in, translated call to action (Trips: Make
    # Your Own Trip, Tours: contact), so it never blocks publishing.
    "enquiry_cta": {"label": "Enquiry call to action", "group": "content", "builtin": True,
                    "fields": ("title", "body", "cta_label", "cta_url")},
    "featured_tours": {"label": "Featured trips / tours", "group": "data", "fields": ("title",)},
    "upcoming_trips": {"label": "Upcoming trips (bookable departures)", "group": "data", "fields": ("title",)},
    "related_destinations": {"label": "Nearby destinations", "group": "data", "fields": ("title",)},
    "testimonials": {"label": "Testimonials (verified reviews)", "group": "data", "fields": ("title",)},
    "related_articles": {"label": "Related articles", "group": "data", "fields": ("title",),
                         "sites": ("tours",), "page_types": ("city",)},
    "city_section": {"label": "City page section (Admin → Content → City Pages)", "group": "city",
                     "sites": ("tours",), "page_types": ("city",)},
}
MANDATORY = ("hero", "breadcrumbs", "intro")
# Parts of the Tours city page template (architectural-canvas CityPage) that a
# city_section block shows, with their content from the city's CMS page.
CITY_SECTIONS = {
    "unique": "Who it is for / what makes it unique",
    "practical": "Practical: which tour, pros & cons, tips, guides, resources, FAQ",
    "longform": "Key facts, chapters, landmarks and gallery",
    "cta": "Closing call to action",
}
LAYOUTS = ("default", "grid", "carousel", "wide", "split")
TEXT_FIELDS = ("title", "subtitle", "cta_label")
RICH_FIELDS = ("body",)
URL_FIELDS = ("image", "video_url", "cta_url", "link")
MAX_ITEMS = 40
DEFAULT_LIMIT = {"featured_tours": 8, "upcoming_trips": 6, "related_destinations": 8, "testimonials": 6,
                 "related_articles": 3}
_VIDEO = re.compile(r"^https://(www\.)?(youtube\.com|youtu\.be|player\.vimeo\.com|vimeo\.com)/", re.I)


class BlockError(SeoValidationError):
    pass


@contextmanager
def savepoint(db: Session):
    """A read that may fail (e.g. no tours schema) without undoing the
    caller's unsaved changes: only its own savepoint is rolled back."""
    sp = db.begin_nested()
    try:
        yield
        sp.commit()
    except Exception:
        sp.rollback()
        raise


def _new_id() -> str:
    return uuid.uuid4().hex[:10]


def available_types(site: str, page_type: str) -> list:
    out = []
    for key, spec in TYPES.items():
        if site not in spec.get("sites", (site,)) or page_type not in spec.get("page_types", (page_type,)):
            continue
        out.append({"type": key, "label": spec["label"], "group": spec["group"], "fields": list(spec.get("fields", ())),
                    "items": list(spec.get("items", ())), "variants": list(spec.get("variants", ())),
                    "limit": key in DEFAULT_LIMIT, "mandatory": key in MANDATORY})
    return out


def default_blocks(site: str, page_type: str) -> list:
    """The block list of a page that has none of its own (NULL)."""
    def b(type_, **binding):
        return {"id": f"default-{type_}{'-' + binding['section'] if 'section' in binding else ''}", "type": type_,
                "visible": True, "heading_level": 2, "layout": "default", "binding": binding}

    head = [b("breadcrumbs"), b("hero"), b("intro")]
    if site == "tours" and page_type == "city":
        # The city page as it is today, plus the upcoming trips of the Trips site.
        return head + [b("city_section", section="unique"), b("featured_tours", limit=8),
                       b("city_section", section="practical"), b("city_section", section="longform"),
                       b("upcoming_trips", limit=6), b("testimonials", limit=6), b("related_articles", limit=3),
                       b("city_section", section="cta"), b("related_destinations", limit=8)]
    if page_type == "country":
        return head + [b("related_destinations", limit=12), b("featured_tours", limit=8), b("upcoming_trips", limit=6),
                       b("testimonials", limit=6), b("enquiry_cta")]
    return head + [b("featured_tours", limit=8), b("upcoming_trips", limit=6), b("testimonials", limit=6),
                   b("related_destinations", limit=8), b("enquiry_cta")]


def blocks_of(lp: models.SeoLandingPage) -> list:
    return list(lp.blocks) if lp.blocks else default_blocks(lp.site, lp.page_type)


# ─────────────────────────────────────────────────────────── cleaning

def _url(value, field: str, label: str) -> Optional[str]:
    v = str(value or "").strip()
    if not v:
        return None
    if " " in v or not (v.startswith("/") or v.startswith("https://") or v.startswith("http://")):
        raise BlockError(f"{label}: '{v[:60]}' is not a valid address.")
    if field == "image" and not seo_media.is_image_url(v):
        raise BlockError(f"{label}: '{v[:60]}' is not an uploaded image.")
    if field == "video_url" and not _VIDEO.match(v):
        raise BlockError(f"{label}: only YouTube or Vimeo videos can be embedded.")
    return v


def clean_blocks(lp: models.SeoLandingPage, raw) -> Optional[list]:
    """Validated page-level block list (None = back to the default list)."""
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise BlockError("Blocks must be a list.")
    allowed = {t["type"] for t in available_types(lp.site, lp.page_type)}
    out, seen = [], set()
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise BlockError(f"Block {i + 1} is not valid.")
        type_ = item.get("type")
        if type_ not in allowed:
            raise BlockError(f"Block type '{type_}' is not available on this page.")
        bid = str(item.get("id") or "").strip() or _new_id()
        if not re.match(r"^[A-Za-z0-9_-]{1,40}$", bid) or bid in seen:
            bid = _new_id()
        seen.add(bid)
        level = item.get("heading_level", 2)
        if level not in (2, 3):
            raise BlockError("Heading level must be H2 or H3.")
        layout = item.get("layout") or "default"
        if layout not in LAYOUTS:
            raise BlockError(f"Unknown layout '{layout}'.")
        binding = item.get("binding") or {}
        if not isinstance(binding, dict):
            raise BlockError("Block settings are not valid.")
        clean = {}
        if type_ in DEFAULT_LIMIT:
            try:
                limit = int(binding.get("limit") or DEFAULT_LIMIT[type_])
            except (TypeError, ValueError):
                limit = DEFAULT_LIMIT[type_]
            clean["limit"] = max(1, min(24, limit))
        if type_ == "city_section":
            if binding.get("section") not in CITY_SECTIONS:
                raise BlockError("Choose which city page section to show.")
            clean["section"] = binding["section"]
        if type_ == "rich_text":
            variant = binding.get("variant") or "custom"
            if variant not in TYPES["rich_text"]["variants"]:
                raise BlockError(f"Unknown text section kind '{variant}'.")
            clean["variant"] = variant
        out.append({"id": bid, "type": type_, "visible": bool(item.get("visible", True)), "heading_level": level,
                    "layout": layout, "binding": clean})
    return out


def clean_content(blocks: list, raw) -> dict:
    """Validated texts of one language: {block_id: {...}} for known blocks."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise BlockError("Block texts must be given per block.")
    by_id = {b["id"]: b for b in blocks}
    out = {}
    for bid, values in raw.items():
        block = by_id.get(bid)
        if block is None or not isinstance(values, dict):
            continue  # a removed block: its texts are dropped
        spec = TYPES[block["type"]]
        label = spec["label"]
        fields = spec.get("fields", ())
        entry = {}
        for f in fields:
            v = values.get(f)
            if f in RICH_FIELDS:
                v = sanitize_rich_html(v)
            elif f in URL_FIELDS:
                v = _url(v, f, label)
            else:
                v = str(v or "").strip()[:300]
            if v:
                entry[f] = v
        if spec.get("items"):
            items = []
            for it in (values.get("items") or [])[:MAX_ITEMS]:
                if not isinstance(it, dict):
                    continue
                row = {}
                for f in spec["items"]:
                    v = it.get(f)
                    if f in RICH_FIELDS:
                        v = sanitize_rich_html(v)
                    elif f in URL_FIELDS:
                        v = _url(v, f, f"{label} item")
                    else:
                        v = str(v or "").strip()[:300]
                    if v:
                        row[f] = v
                if row:
                    items.append(row)
            if items:
                entry["items"] = items
        if entry:
            out[bid] = entry
    return out


def clean_mapping(db: Session, lp: models.SeoLandingPage, raw) -> Optional[dict]:
    """{pinned: [slug…] (in order), excluded: [slug…]} of the page's own site
    (Trips: trips, Tours: tours). None = automatic only."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise BlockError("The mapping is not valid.")
    from .seo_landing import site_trip_type, trip_type_of

    want = site_trip_type(lp.site)
    known = {t.slug: t for t in db.query(models.Trip).filter(models.Trip.slug.isnot(None)).all()}
    out = {}
    for key in ("pinned", "excluded"):
        slugs = []
        for s in raw.get(key) or []:
            s = str(s or "").strip()
            if not s or s in slugs:
                continue
            trip = known.get(s)
            if trip is None or trip_type_of(trip) not in ("both", want):
                raise BlockError(f"'{s}' is not a {'trip' if want == 'trip' else 'tour'} of this website.")
            slugs.append(s)
        out[key] = slugs
    if set(out["pinned"]) & set(out["excluded"]):
        raise BlockError("A trip cannot be pinned and excluded at the same time.")
    return out if (out["pinned"] or out["excluded"]) else None


# ─────────────────────────────────────────────────────────── validation

def _has_content(type_: str, entry: dict) -> bool:
    spec = TYPES[type_]
    if spec.get("items"):
        need = spec["item_required"]
        return any(it.get(need) for it in entry.get("items") or [])
    if type_ == "video":
        return bool(entry.get("video_url"))
    if type_ == "enquiry_cta":
        return bool(entry.get("cta_label"))
    return bool(entry.get("title") or entry.get("body"))


def _images(entry: dict) -> list:
    out = [entry["image"]] if entry.get("image") else []
    out += [it["image"] for it in entry.get("items") or [] if it.get("image")]
    return out


def validate(db: Session, lp: models.SeoLandingPage, published: list) -> tuple:
    """(errors, warnings) for publishing the given language versions."""
    errors, warnings = [], []
    blocks = blocks_of(lp)
    visible = {b["type"] for b in blocks if b.get("visible", True)}
    for t in MANDATORY:
        if t not in visible:
            errors.append(f"The {TYPES[t]['label'].split(' (')[0].lower()} block is required (Blocks tab).")
    for loc in published:
        content = loc.blocks or {}
        for b in blocks:
            spec = TYPES[b["type"]]
            if not b.get("visible", True) or spec["group"] != "content":
                continue
            entry = content.get(b["id"]) or {}
            if not _has_content(b["type"], entry) and not spec.get("builtin"):
                errors.append(f"[{loc.locale}] The block '{spec['label']}' has no content in this language (Blocks tab).")
                continue
            for img in _images(entry):
                if not seo_media.alt_for(db, img, loc.locale):
                    errors.append(f"[{loc.locale}] An image of the block '{spec['label']}' has no alt text (Media).")
                    break
    if "testimonials" in visible:
        from .seo_landing import mapped_trip_slugs

        if not testimonials(db, lp, mapped_trip_slugs(db, lp), 1):
            warnings.append("No verified review mentions this place yet: the testimonials block stays hidden.")
    return errors, warnings


def own_texts(loc: models.SeoLandingLocale) -> list:
    """Plain texts written for this page (originality check of the score)."""
    texts = [loc.intro or ""]
    for entry in (loc.blocks or {}).values():
        texts.append(entry.get("body") or "")
        texts += [it.get("body") or "" for it in entry.get("items") or []]
    return [t for t in (re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x)).strip() for x in texts) if t]


# ─────────────────────────────────────────────────────────── data blocks

def upcoming_departures(db: Session, lp: models.SeoLandingPage, limit: int) -> list:
    """Open departures still bookable online (booking closes the trip's lead
    days before departure, Europe/Madrid day) of the Trips-site trips of the
    city / country, soonest first."""
    from . import booking_window, crud, next_departures
    from .seo_landing import TRIP_HIDDEN_STATUSES, trip_type_of

    q = db.query(models.Trip).filter(models.Trip.slug.isnot(None))
    if lp.page_type == "city":
        q = q.filter(models.Trip.destination_id == lp.destination_id)
    else:
        q = q.join(models.Destination, models.Trip.destination_id == models.Destination.id) \
            .filter(models.Destination.country == lp.country)
    try:
        with savepoint(db):
            trips = q.filter(models.Trip.status.notin_(TRIP_HIDDEN_STATUSES)).all()
    except Exception:  # noqa: BLE001
        return []
    today = next_departures.company_today()
    out = []
    for trip in trips:
        if trip_type_of(trip) not in ("both", "trip"):
            continue
        try:
            with savepoint(db):
                meta = crud._parse_trip_metadata(trip)
                deps = crud._trip_departures(trip)
                lead = crud.trip_booking_policy(meta, db).get("bookingLeadDays")
        except Exception:  # noqa: BLE001 — one unreadable trip never breaks the page
            continue
        if crud.trip_type_of(trip, meta, deps) != "open":
            continue
        future = next_departures.future_departures(deps, today, next_departures._cancelled_days(trip, meta))
        for dep in future:
            if int(dep.get("availableSlots") or 0) <= 0 or booking_window.is_closed(dep["date"], lead, today):
                continue
            out.append({"trip_slug": trip.slug, "trip_title": trip.title, "date": dep["date"],
                        "return_date": dep.get("returnDate"), "available_slots": dep.get("availableSlots"),
                        "booking_closes_on": booking_window.closes_on_iso(dep["date"], lead)})
    out.sort(key=lambda d: (d["date"], d["trip_title"] or ""))
    return out[:limit]


def _mentions(text: Optional[str], name: Optional[str]) -> bool:
    if not text or not name:
        return False
    norm = lambda v: re.sub(r"[^a-z0-9]+", " ", __import__("unicodedata").normalize("NFKD", v)  # noqa: E731
                            .encode("ascii", "ignore").decode().lower()).strip()
    return f" {norm(name)} " in f" {norm(text)} "


def testimonials(db: Session, lp: models.SeoLandingPage, trip_slugs: list, limit: int) -> list:
    """Verified reviews only: the reviews entered in Admin → Content → Reviews
    (active, about a trip of this page or naming the city / country), the
    Tours reviews naming it (Tours site) and reviews left by travellers who
    booked a trip of this page. Never invented, never Google."""
    from .seo_landing import _destination

    dest = _destination(db, lp)
    place = dest.name if dest else lp.country
    out, seen = [], set()

    def add(body, author, context, rating=None):
        key = re.sub(r"\W+", "", (body or "").lower())[:120]
        if not body or not key or key in seen:
            return
        seen.add(key)
        out.append({"body": body.strip(), "author": (author or "").strip() or None,
                    "context": (context or "").strip() or None, "rating": rating})

    slugs = set(trip_slugs)
    try:
        with savepoint(db):
            site_reviews = db.query(models.SiteReview).filter(models.SiteReview.is_active.isnot(False)) \
                .order_by(models.SiteReview.year.desc(), models.SiteReview.sort_order).all()
    except Exception:  # noqa: BLE001
        site_reviews = []
    for r in site_reviews:
        if r.trip_slug in slugs or _mentions(f"{r.trip_title} {r.location or ''}", place):
            add(r.content, r.author_name, r.trip_title, r.rating)
    try:
        with savepoint(db):
            rows = db.query(models.TripReview).join(models.Trip, models.TripReview.trip_id == models.Trip.id) \
                .filter(models.Trip.slug.in_(slugs), models.TripReview.booking_id.isnot(None)).all() if slugs else []
            found = [(r.body, getattr(r.reviewer, "full_name", None), r.trip.title if r.trip else None, r.rating) for r in rows]
    except Exception:  # noqa: BLE001
        found = []
    for args in found:
        add(*args)
    if lp.site == "tours":
        try:
            from sqlalchemy import text as sql

            with savepoint(db):
                tour_rows = db.execute(sql("SELECT context_location, author_name, body FROM tours.reviews "
                                           "ORDER BY created_at DESC")).fetchall()
        except Exception:  # noqa: BLE001 — no tours schema (tests)
            tour_rows = []
        for row in tour_rows:
            if _mentions(row[0], place):
                add(row[2], row[1], row[0])
    return out[:limit]


def related_pages(db: Session, lp: models.SeoLandingPage, locale: str, limit: int) -> list:
    """Other published landing pages of the site in this language: a country
    page lists its cities; a city page its country's other cities first."""
    rows = db.query(models.SeoLandingLocale).filter(
        models.SeoLandingLocale.site == lp.site, models.SeoLandingLocale.locale == locale,
        models.SeoLandingLocale.status == "published", models.SeoLandingLocale.landing_id != lp.id).all()
    pages = [r for r in rows if r.landing.status == "published" and r.landing.page_type == "city"]
    same = [r for r in pages if r.landing.country == lp.country]
    others = [] if lp.page_type == "country" else [r for r in pages if r.landing.country != lp.country]
    out = []
    for r in sorted(same, key=lambda r: r.breadcrumb_label or "") + sorted(others, key=lambda r: r.breadcrumb_label or ""):
        out.append({"path": r.path, "name": r.breadcrumb_label or r.h1, "country": r.landing.country,
                    "image": r.landing.hero_image, "image_alt": seo_media.alt_for(db, r.landing.hero_image, locale)})
    return out[:limit]


def public_blocks(db: Session, lp: models.SeoLandingPage, loc: models.SeoLandingLocale, trip_slugs: list) -> list:
    """The page's visible blocks for one published language, with their data."""
    content = loc.blocks or {}
    out = []
    for b in blocks_of(lp):
        if not b.get("visible", True):
            continue
        spec = TYPES.get(b["type"])
        if spec is None:
            continue
        entry = dict(content.get(b["id"]) or {})
        item = {"id": b["id"], "type": b["type"], "heading_level": b.get("heading_level", 2),
                "layout": b.get("layout") or "default", **{k: v for k, v in (b.get("binding") or {}).items()}}
        limit = (b.get("binding") or {}).get("limit") or DEFAULT_LIMIT.get(b["type"], 6)
        if spec["group"] == "content":
            if not _has_content(b["type"], entry) and not spec.get("builtin"):
                continue
            for it in entry.get("items") or []:
                if it.get("image"):
                    it["image_alt"] = seo_media.alt_for(db, it["image"], loc.locale)
            if entry.get("image"):
                entry["image_alt"] = seo_media.alt_for(db, entry["image"], loc.locale)
        elif b["type"] == "featured_tours":
            item["slugs"] = trip_slugs[:limit]
        elif b["type"] == "upcoming_trips":
            item["departures"] = upcoming_departures(db, lp, limit)
            if not item["departures"]:
                continue
        elif b["type"] == "related_destinations":
            item["pages"] = related_pages(db, lp, loc.locale, limit)
            if not item["pages"]:
                continue
        elif b["type"] == "testimonials":
            item["reviews"] = testimonials(db, lp, trip_slugs, limit)
        out.append({**item, **entry})
    return out

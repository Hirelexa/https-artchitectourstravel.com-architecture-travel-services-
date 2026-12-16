"""SEO Overview — SEO Management Phase 2.

Per site (trips | tours):
  * the page inventory: the website's own sitemap.xml (TRIPS_SITE_URL /
    TOURS_SITE_URL; the exact list of public URLs), else a list built from the
    database (static pages, trips, landing pages) — cached 10 minutes;
  * pages without their own meta title / description per language (they use
    the website's built-in values), noindex pages;
  * duplicate meta titles / descriptions / landing-page H1s per language;
  * images without alt text per language (app/seo_media.scan_usage);
  * internal links in the CMS content that lead nowhere (broken) or through a
    redirect (should point to the final URL).
"""
from __future__ import annotations

import logging
import os
import re
import time
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from . import models, seo_media, seo_redirects
from .seo_pages import SITES, normalise_path

logger = logging.getLogger(__name__)

SITE_LOCALES = {"trips": ("en", "es", "fr"), "tours": ("en", "es", "fr", "pt", "ca")}
TRIPS_STATIC = ["/", "/trips", "/trips/next-departures", "/destinations", "/services", "/make-your-own-trip",
                "/club", "/about", "/contact", "/legal-note"]
TOURS_STATIC = ["/", "/destinations", "/tours", "/tours-display", "/tailor-made-tours", "/tour-packages",
                "/architecture-trips", "/architecture-workshops", "/architecture-talks", "/events", "/blog",
                "/about", "/reviews", "/csr", "/contact", "/newsletter", "/legal-note"]
# Valid internal destinations that are not pages of the sitemap.
ALWAYS_OK = re.compile(r"^/(login|register|create-trip|book/|my-trip/|pay/|uploads/|images/|og/|_serverfn|"
                       r"sitemap\.xml|robots\.txt|llms\.txt|world-map\.svg|favicon|documents/|make-your-own-trip/[^/]+/book)")
# Trips CMS pages that are not custom /pages/<slug> pages (admin siteUrls.js NON_CUSTOM_CMS_PAGES).
CORE_TRIPS_CMS_PAGES = {
    "home", "trips", "club", "services", "about", "contact", "global-header", "global-footer", "calendar",
    "discounts", "tailor-made", "workshops", "talks", "csr", "events", "tour-packages", "seo", "url-redirects",
    "legal-note", "newsletter", "destinations",
}
LOCALE_PREFIX = re.compile(r"^/(es|fr|pt|ca)(?=/|$)")
_CACHE: dict = {}
_TTL = 600


def _site_origin(site: str) -> Optional[str]:
    if site == "trips":
        try:
            from .public_urls import trips_site_base

            base = trips_site_base()
        except Exception:  # noqa: BLE001
            base = None
        return base or (os.getenv("TRIPS_SITE_URL") or "").strip().rstrip("/") or None
    return (os.getenv("TOURS_SITE_URL") or os.getenv("TOURS_FRONTEND_URL") or "").strip().rstrip("/") or None


def _strip_locale(path: str) -> str:
    return LOCALE_PREFIX.sub("", path) or "/"


def _sitemap_paths(site: str) -> Optional[set]:
    origin = _site_origin(site)
    if not origin:
        return None
    try:
        req = urllib.request.Request(f"{origin}/sitemap.xml", headers={"User-Agent": "artchitectours-seo-overview"})
        with urllib.request.urlopen(req, timeout=20) as res:
            xml = res.read().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 — site unreachable: database inventory
        logger.info("SEO overview: sitemap of %s unavailable: %s", site, exc)
        return None
    paths = set()
    for loc in re.findall(r"<loc>([^<]+)</loc>", xml):
        p = normalise_path(loc.replace("&amp;", "&"))
        paths.add(_strip_locale(p))
    return paths or None


def _database_paths(db: Session, site: str) -> set:
    from .seo_landing import TRIP_HIDDEN_STATUSES, site_trip_type, tours_city_slugs, trip_type_of

    paths = set(TRIPS_STATIC if site == "trips" else TOURS_STATIC)
    try:
        # The site's own public trips (Trips: /trips/<slug>) or tours (Tours: /tour/<slug>).
        want, prefix = site_trip_type(site), ("/trips/" if site == "trips" else "/tour/")
        trips = db.query(models.Trip).filter(models.Trip.slug.isnot(None),
                                             models.Trip.status.notin_(TRIP_HIDDEN_STATUSES)).all()
        for trip in trips:
            if trip_type_of(trip) in ("both", want):
                paths.add(normalise_path(prefix + trip.slug))
        if site == "tours":
            for public, _database in tours_city_slugs(db).values():
                paths.add(normalise_path(f"/destinations/{public}"))
    except Exception:  # noqa: BLE001
        db.rollback()
    return paths


def inventory(db: Session, site: str) -> tuple:
    hit = _CACHE.get(site)
    if hit and time.monotonic() - hit[0] < _TTL:
        paths, source = hit[1], hit[2]
    else:
        sm = _sitemap_paths(site)
        paths, source = (sm, "sitemap") if sm else (_database_paths(db, site), "database")
        _CACHE[site] = (time.monotonic(), paths, source)
    paths = set(paths)
    for (path,) in db.query(models.SeoLandingLocale.path).filter(models.SeoLandingLocale.site == site).all():
        paths.add(path)
    if site == "trips":
        # Custom pages (/pages/<slug>) are not in the Trips sitemap.
        try:
            for (slug,) in db.query(models.CmsPage.slug).all():
                if slug and slug not in CORE_TRIPS_CMS_PAGES:
                    paths.add(normalise_path(f"/pages/{slug}"))
        except Exception:  # noqa: BLE001
            db.rollback()
    return paths, source


# ─────────────────────────────────────────────────────────── internal links

def _cms_links(db: Session, site: str) -> list:
    """(link, where) for every internal link stored in the site's CMS."""
    if site == "trips":
        page_m, sec_m, item_m, tr_m, itr_m = (models.CmsPage, models.CmsSection, models.CmsSectionItem,
                                              models.CmsSectionTranslation, models.CmsSectionItemTranslation)
    else:
        try:
            from backend.tours_service.app import models as tm
        except Exception:  # noqa: BLE001
            return []
        page_m, sec_m, item_m, tr_m, itr_m = (tm.CmsPage, tm.CmsSection, tm.CmsSectionItem,
                                              tm.CmsSectionTranslation, tm.CmsSectionItemTranslation)
    out = []

    def collect(value, where):
        if not isinstance(value, str) or not value:
            return
        for href in re.findall(r'href="(/[^"#?]*)', value):
            out.append((href, where))
        for href in re.findall(r'"(?:to|link|href|url)"\s*:\s*"(/[^"#?]*)', value):
            out.append((href, where))
        v = value.strip()
        if v.startswith("/") and not v.startswith("//") and " " not in v and len(v) < 300:
            out.append((re.split(r"[?#]", v)[0], where))

    skip = {"seo", "url-redirects"}
    try:
        for page in db.query(page_m).all():
            if page.slug in skip:
                continue
            for sec in db.query(sec_m).filter(sec_m.page_id == page.id).all():
                where = f"{page.slug} › {sec.section_key}"
                for f in ("body", "image_url", "media_json"):
                    collect(getattr(sec, f, None), where)
                for tr in db.query(tr_m).filter(tr_m.section_id == sec.id).all():
                    collect(tr.body, f"{where} ({tr.language})")
                for item in db.query(item_m).filter(item_m.section_id == sec.id).all():
                    for f in ("link_url", "body", "image_url"):
                        collect(getattr(item, f, None), f"{where} (row)")
                    for tr in db.query(itr_m).filter(itr_m.item_id == item.id).all():
                        collect(tr.link_url, f"{where} (row, {tr.language})")
                        collect(tr.body, f"{where} (row, {tr.language})")
    except Exception:  # noqa: BLE001
        db.rollback()
    return out


def link_check(db: Session, site: str, paths: set) -> tuple:
    broken, redirected, seen = [], [], set()
    for raw, where in _cms_links(db, site):
        link = _strip_locale(normalise_path(raw))
        key = (link, where)
        if key in seen or ALWAYS_OK.match(link):
            continue
        seen.add(key)
        final, hops, _ = seo_redirects.final_target(db, site, None, link)
        if hops:
            redirected.append({"link": link, "target": final, "where": where})
            continue
        if link not in paths:
            broken.append({"link": link, "where": where})
    return broken, redirected


# ─────────────────────────────────────────────────────────── overview

def _dupes(values: dict) -> list:
    out = []
    for (locale, value), paths in values.items():
        if len(paths) > 1:
            out.append({"locale": locale, "value": value, "paths": sorted(paths)})
    return sorted(out, key=lambda d: (d["locale"], d["value"]))


def overview(db: Session, site: str) -> dict:
    if site not in SITES:
        raise ValueError(f"Unknown site '{site}'.")
    locales = SITE_LOCALES[site]
    paths, source = inventory(db, site)
    rows = db.query(models.SeoPage).filter(models.SeoPage.site == site).all()
    by_path = defaultdict(dict)
    titles, descs = defaultdict(set), defaultdict(set)
    noindex = []
    for r in rows:
        by_path[r.path][r.locale] = r
        if r.title:
            titles[(r.locale, r.title.strip().lower())].add(r.path)
        if r.description:
            descs[(r.locale, r.description.strip().lower())].add(r.path)
        if r.robots_index is False:
            noindex.append({"path": r.path, "locale": r.locale})
    missing = []
    for path in sorted(paths):
        miss = [loc for loc in locales if not (by_path[path].get(loc) and by_path[path][loc].title and by_path[path][loc].description)]
        if miss:
            missing.append({"path": path, "locales": miss})
    h1s = defaultdict(set)
    for loc in db.query(models.SeoLandingLocale).filter(models.SeoLandingLocale.site == site).all():
        if loc.h1:
            h1s[(loc.locale, loc.h1.strip().lower())].add(loc.path)
    statuses = defaultdict(int)
    for (st,) in db.query(models.SeoLandingPage.status).filter(models.SeoLandingPage.site == site).all():
        statuses[st] += 1
    media = seo_media.media_list(db, site, limit=5000)
    missing_alt = {loc: sum(1 for m in media if not m["alt"].get(loc)) for loc in locales}
    broken, redirected = link_check(db, site, paths)
    return {
        "site": site, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inventory": {"source": source, "pages": len(paths), "locales": list(locales)},
        "missing_meta": {"count": len(missing), "items": missing[:300]},
        "duplicate_titles": _dupes(titles), "duplicate_descriptions": _dupes(descs), "duplicate_h1": _dupes(h1s),
        "noindex": sorted(noindex, key=lambda d: (d["path"], d["locale"])),
        "missing_alt": {"images": len(media), "by_locale": missing_alt,
                        "items": [{"url": m["url"], "used": m["used"], "where": m["usage"][0]["where"] if m["usage"] else ""}
                                  for m in media if not m["alt"].get("en")][:100]},
        "broken_links": broken[:300], "redirected_links": redirected[:300],
        "landing_pages": dict(statuses),
    }


def clear_cache() -> None:
    _CACHE.clear()



# ─────────────────────────────────────────────────────────── dashboard (Phase 6)

def dashboard(db: Session, site: str) -> dict:
    """Landing pages by status and the ones needing attention (blocking
    errors, unreviewed machine translations, low internal score)."""
    from . import seo_landing

    if site not in SITES:
        raise ValueError(f"Unknown site '{site}'.")
    counts = {"total": 0, "draft": 0, "review": 0, "published": 0, "archived": 0}
    attention = []
    for lp in db.query(models.SeoLandingPage).filter(models.SeoLandingPage.site == site).all():
        counts["total"] += 1
        counts[lp.status] = counts.get(lp.status, 0) + 1
        if lp.status == "archived":
            continue
        report = seo_landing.validate(db, lp)
        scores = {loc.locale: seo_landing.score(db, lp, loc.locale)["total"] for loc in lp.locales}
        dest = seo_landing._destination(db, lp)
        reasons = []
        if report["errors"]:
            reasons.append(f"{len(report['errors'])} blocking problem(s)")
        unreviewed = [loc.locale for loc in lp.locales if loc.machine_translated]
        if unreviewed:
            reasons.append("machine translation to review: " + ", ".join(unreviewed))
        low = [f"{k} {v}" for k, v in scores.items() if v < 70]
        if low:
            reasons.append("score under 70: " + ", ".join(low))
        if lp.status == "review":
            reasons.append("waiting for approval" if not lp.approved_at else "approved, not published yet")
        if reasons:
            attention.append({"id": lp.id, "name": dest.name if dest else lp.country, "type": lp.page_type,
                              "status": lp.status, "reasons": reasons, "errors": report["errors"][:5],
                              "scores": scores})
    attention.sort(key=lambda a: (a["status"] != "published", -len(a["errors"])))
    return {"site": site, "counts": counts, "attention": attention}

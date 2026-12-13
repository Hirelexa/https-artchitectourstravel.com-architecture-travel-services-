"""Trips-site URL redirects (client feedback 05/12 #11-#13, shared contract C4).

Whenever a CMS custom page slug (``/pages/{slug}``) or a trip slug
(``/trips/{slug}``) changes, the old path must keep working: a redirect
old -> new is stored in the we_travel CMS, page ``url-redirects``, section
``redirects``, one item per redirect ``{title: "/old/path", link_url: "/new/path"}``.
The list is public through ``GET /cms/pages/url-redirects`` (lang ENG) and the
Trips site answers 301 for an exact path match (grid-journey ``src/start.ts``).

Bookkeeping rules:

* chains are collapsed: an existing X -> old becomes X -> new;
* a redirect whose source equals the new path is removed (that URL is live
  again), so is any redirect that would point to itself;
* creating a page / trip at a path that is a redirect source removes that
  redirect (otherwise the new page could never be reached).

Writing a redirect must never break the save that triggered it: callers use
``safe_record_redirect`` / ``safe_drop_redirect``, which log and roll back the
redirect change only.
"""
from __future__ import annotations

import logging
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from . import models

logger = logging.getLogger(__name__)

REDIRECTS_PAGE_SLUG = "url-redirects"
REDIRECTS_SECTION_KEY = "redirects"
# CMS pages that are not Trips-site custom pages: renaming them never creates
# a /pages/... redirect.
NON_PAGE_CMS_SLUGS = {REDIRECTS_PAGE_SLUG, "seo", "global-header", "global-footer"}


def normalize_path(path) -> Optional[str]:
    """``"trips/x/"`` -> ``"/trips/x"``; full URLs are kept as typed (minus a
    trailing slash). Blank -> None."""
    value = str(path or "").strip()
    if not value:
        return None
    if not value.startswith(("/", "http://", "https://")):
        value = "/" + value
    if len(value) > 1 and value.endswith("/"):
        value = value.rstrip("/") or "/"
    return value


def trip_path(slug: Optional[str]) -> Optional[str]:
    return normalize_path(f"/trips/{slug}") if slug else None


def page_path(slug: Optional[str]) -> Optional[str]:
    return normalize_path(f"/pages/{slug}") if slug else None


def _section(db: Session, create: bool) -> Optional[models.CmsSection]:
    page = db.query(models.CmsPage).filter(models.CmsPage.slug == REDIRECTS_PAGE_SLUG).first()
    if page is None:
        if not create:
            return None
        page = models.CmsPage(slug=REDIRECTS_PAGE_SLUG, title="URL redirects", is_published=True)
        db.add(page)
        db.flush()
    section = (
        db.query(models.CmsSection)
        .filter(models.CmsSection.page_id == page.id, models.CmsSection.section_key == REDIRECTS_SECTION_KEY)
        .first()
    )
    if section is None:
        if not create:
            return None
        section = models.CmsSection(page_id=page.id, section_key=REDIRECTS_SECTION_KEY, title="Redirects", sort_order=0)
        db.add(section)
        db.flush()
    return section


def _rows(db: Session, item: models.CmsSectionItem) -> list:
    return (
        db.query(models.CmsSectionItemTranslation)
        .filter(models.CmsSectionItemTranslation.item_id == item.id)
        .all()
    )


def _source_target(db: Session, item: models.CmsSectionItem) -> Tuple[Optional[str], Optional[str]]:
    """(source, target) as the public ENG read returns them: the ENG row's
    values when set, else the item's own columns."""
    eng = next((r for r in _rows(db, item) if str(r.language or "").upper() == "ENG"), None)
    source = eng.title if (eng is not None and eng.title is not None) else item.title
    target = eng.link_url if (eng is not None and eng.link_url is not None) else item.link_url
    return normalize_path(source), normalize_path(target)


def _set(db: Session, item: models.CmsSectionItem, source: str, target: str) -> None:
    item.title = source
    item.link_url = target
    rows = _rows(db, item)
    if not any(str(r.language or "").upper() == "ENG" for r in rows):
        db.add(models.CmsSectionItemTranslation(item_id=item.id, language="ENG", title=source, link_url=target))
    for row in rows:
        row.title = source
        row.link_url = target


def list_redirects(db: Session) -> List[dict]:
    section = _section(db, create=False)
    if section is None:
        return []
    out = []
    for item in section.items:
        source, target = _source_target(db, item)
        if source and target:
            out.append({"id": item.id, "from": source, "to": target})
    return out


def record_redirect(db: Session, old_path, new_path) -> bool:
    """Store old -> new (see module docstring). Commits. Returns True when a
    redirect was written."""
    old, new = normalize_path(old_path), normalize_path(new_path)
    if not old or not new or old == new:
        return False
    section = _section(db, create=True)
    found = False
    max_order = -1
    for item in list(section.items):
        max_order = max(max_order, item.sort_order or 0)
        source, target = _source_target(db, item)
        if source == new:
            db.delete(item)  # the new path is live: never redirect it away
            continue
        if source == old:
            if found:
                db.delete(item)  # duplicate rule for the same source
                continue
            _set(db, item, old, new)
            found = True
            continue
        if target == old and source:
            _set(db, item, source, new)  # collapse the chain X -> old -> new
    if not found:
        item = models.CmsSectionItem(section_id=section.id, title=old, link_url=new, sort_order=max_order + 1)
        db.add(item)
        db.flush()
        db.add(models.CmsSectionItemTranslation(item_id=item.id, language="ENG", title=old, link_url=new))
    db.commit()
    # SEO Management Phase 2: the redirects table is the source the websites
    # read; this CMS list is kept as a mirror for older site builds.
    from .seo_redirects import mirror_trips

    mirror_trips(db, old, new)
    return True


def drop_redirect_from(db: Session, path) -> int:
    """Remove the redirects whose source is ``path`` (a page / trip now lives
    there). Commits when something was removed. Returns the number removed."""
    target_path = normalize_path(path)
    if target_path:
        # SEO Management Phase 2: the redirects table (what the websites read).
        from .seo_redirects import drop_source

        if drop_source(db, "trips", target_path):
            db.commit()
    section = _section(db, create=False) if target_path else None
    if section is None:
        return 0
    removed = 0
    for item in list(section.items):
        source, _ = _source_target(db, item)
        if source == target_path:
            db.delete(item)
            removed += 1
    if removed:
        db.commit()
    return removed


def _safe(fn, db: Session, *args):
    try:
        return fn(db, *args)
    except Exception as exc:  # noqa: BLE001 - never break the save that triggered it
        logger.exception("URL redirect bookkeeping failed (%s %s): %s", fn.__name__, args, exc)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None


def safe_record_redirect(db: Session, old_path, new_path):
    return _safe(record_redirect, db, old_path, new_path)


def safe_drop_redirect(db: Session, path):
    return _safe(drop_redirect_from, db, path)

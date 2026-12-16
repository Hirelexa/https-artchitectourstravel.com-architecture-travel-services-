"""URL redirects of the Trips and Tours sites — SEO Management Phase 2.

One ``seo_redirects`` row per (site, locale, source): ``source`` and
``target`` are site paths WITHOUT a language prefix (a target may also be a
full https:// URL); ``locale`` NULL = every language; ``code`` 301 or 302.
The websites read ``GET /api/v1/public/seo/redirects?site=…`` and answer with
that status for an exact path match (before their static migration maps).

Rules when saving (``save``):
  * a source equal to its target, or a redirect that would loop back to its
    own source through other redirects, is refused (SeoRedirectError);
  * chains are collapsed: an existing X → source becomes X → final target,
    and a target that is itself redirected is replaced by its final target;
  * saving the same source again updates it.
A path that becomes a live page again is removed as a source (``drop_source``).

The older Trips list (CMS page ``url-redirects``, app/url_redirects.py) keeps
working: every change there is mirrored here (and imported once at start-up).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from . import models
from .seo_pages import LOCALES, SITES, SeoValidationError, normalise_path

CODES = (301, 302)
MAX_CHAIN = 20
IMPORT_MARKER = "phase2-cms-redirects"


class SeoRedirectError(SeoValidationError):
    pass


def _clean_target(target: str) -> str:
    t = (target or "").strip()
    if re.match(r"^https?://", t, re.I):
        if " " in t:
            raise SeoRedirectError("The target address contains spaces.")
        return t
    if not t:
        raise SeoRedirectError("A redirect needs a target.")
    return normalise_path(t)


def _clean(site: str, locale: Optional[str], source: str, target: str, code) -> tuple:
    site = (site or "").strip().lower()
    if site not in SITES:
        raise SeoRedirectError(f"Unknown site '{site}'.")
    loc = (locale or "").strip().lower() or None
    if loc is not None and loc not in LOCALES:
        raise SeoRedirectError(f"Unknown language '{locale}'.")
    src = normalise_path(source)
    if not (source or "").strip() or src == "/":
        raise SeoRedirectError("The home page cannot be redirected.")
    try:
        code = int(code or 301)
    except (TypeError, ValueError):
        code = 0
    if code not in CODES:
        raise SeoRedirectError("The redirect type must be 301 (permanent) or 302 (temporary).")
    tgt = _clean_target(target)
    if tgt == src:
        raise SeoRedirectError("A page cannot redirect to itself.")
    return site, loc, src, tgt, code


def _rows(db: Session, site: str, locale: Optional[str]):
    """Redirects that apply to `locale` (its own + the all-language ones)."""
    q = db.query(models.SeoRedirect).filter(models.SeoRedirect.site == site)
    rows = q.all()
    return [r for r in rows if r.locale in (None, locale)]


def final_target(db: Session, site: str, locale: Optional[str], path: str, exclude_id: Optional[str] = None) -> tuple:
    """Follow the redirects from `path`: (final target, hops, looped)."""
    by_source = {}
    for r in _rows(db, site, locale):
        if r.id == exclude_id:
            continue
        # A language-specific rule wins over the all-language one.
        if r.source not in by_source or r.locale is not None:
            by_source[r.source] = r.target
    seen = {path}
    current, hops = path, 0
    while current in by_source and hops < MAX_CHAIN:
        current = by_source[current]
        hops += 1
        if current in seen:
            return current, hops, True
        seen.add(current)
    return current, hops, False


def save(db: Session, site: str, source: str, target: str, code=301, locale: Optional[str] = None,
         reason: str = "manual", user_id: Optional[str] = None, redirect_id: Optional[str] = None) -> tuple:
    """Create / update a redirect. Returns (row, notes) — notes list the chains
    that were collapsed."""
    site, loc, src, tgt, code = _clean(site, locale, source, target, code)
    notes = []
    row = None
    if redirect_id:
        row = db.query(models.SeoRedirect).filter(models.SeoRedirect.id == redirect_id).first()
    if row is None:
        row = (
            db.query(models.SeoRedirect)
            .filter(models.SeoRedirect.site == site, models.SeoRedirect.source == src,
                    models.SeoRedirect.locale.is_(None) if loc is None else models.SeoRedirect.locale == loc)
            .first()
        )
    exclude = row.id if row is not None else None
    if not tgt.startswith("http"):
        final, hops, looped = final_target(db, site, loc, tgt, exclude_id=exclude)
        if looped or final == src:
            raise SeoRedirectError(f"This would create a redirect loop ({src} → {tgt} → … → {src}).")
        if hops:
            notes.append(f"{tgt} is itself redirected: {src} now points straight to {final}.")
            tgt = final
    # Collapse X → src into X → tgt (chains of one hop at most).
    for other in _rows(db, site, loc):
        if other.id == exclude or other.target != src:
            continue
        if other.source == tgt:
            db.delete(other)  # tgt → src would now loop: tgt is the live page
            notes.append(f"Removed {other.source} → {src} (it would loop).")
            continue
        other.target = tgt
        other.updated_at = datetime.now(timezone.utc)
        notes.append(f"{other.source} now points straight to {tgt}.")
    if row is None:
        row = models.SeoRedirect(site=site, locale=loc, source=src)
        db.add(row)
    row.site, row.locale, row.source, row.target, row.code = site, loc, src, tgt, code
    row.reason = reason or row.reason or "manual"
    row.created_by = row.created_by or user_id
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return row, notes


def delete(db: Session, redirect_id: str) -> bool:
    row = db.query(models.SeoRedirect).filter(models.SeoRedirect.id == redirect_id).first()
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True


def drop_source(db: Session, site: str, path: str, locale: Optional[str] = None) -> int:
    """A page now lives at `path`: it must not redirect away any more."""
    src = normalise_path(path)
    q = db.query(models.SeoRedirect).filter(models.SeoRedirect.site == site, models.SeoRedirect.source == src)
    if locale is not None:
        q = q.filter((models.SeoRedirect.locale.is_(None)) | (models.SeoRedirect.locale == locale))
    n = q.delete(synchronize_session=False)
    db.flush()  # the caller commits
    return n


def to_dict(row: models.SeoRedirect) -> dict:
    return {
        "id": row.id, "site": row.site, "locale": row.locale, "source": row.source, "target": row.target,
        "code": row.code, "reason": row.reason,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def list_all(db: Session, site: Optional[str] = None, q: Optional[str] = None) -> list:
    query = db.query(models.SeoRedirect)
    if site:
        query = query.filter(models.SeoRedirect.site == site)
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.filter(models.SeoRedirect.source.ilike(like) | models.SeoRedirect.target.ilike(like))
    return [to_dict(r) for r in query.order_by(models.SeoRedirect.site, models.SeoRedirect.source)]


def public_list(db: Session, site: str) -> list:
    if site not in SITES:
        raise SeoRedirectError(f"Unknown site '{site}'.")
    rows = db.query(models.SeoRedirect).filter(models.SeoRedirect.site == site).all()
    return [{"source": r.source, "target": r.target, "code": r.code, "locale": r.locale} for r in rows]


# ─────────────────────────────────────────────────────────── import / mirror

def mirror_trips(db: Session, old_path: str, new_path: str) -> None:
    """Called by app/url_redirects.record_redirect (Trips slug changes)."""
    try:
        save(db, "trips", old_path, new_path, 301, None, reason="slug-change")
    except SeoRedirectError:
        db.rollback()


def import_cms_redirects(db: Session, force: bool = False) -> dict:
    """Copy the Trips CMS list (page url-redirects) into seo_redirects once."""
    from . import url_redirects
    from .seo_pages import _markers, _set_markers

    stats = {"imported": 0, "skipped": False}
    markers = _markers(db)
    if IMPORT_MARKER in markers and not force:
        stats["skipped"] = True
        return stats
    for item in url_redirects.list_redirects(db):
        exists = (
            db.query(models.SeoRedirect)
            .filter(models.SeoRedirect.site == "trips", models.SeoRedirect.locale.is_(None),
                    models.SeoRedirect.source == normalise_path(item["from"]))
            .first()
        )
        if exists is not None:
            continue
        try:
            save(db, "trips", item["from"], item["to"], 301, None, reason="import")
            stats["imported"] += 1
        except SeoRedirectError:
            db.rollback()
    markers = _markers(db)
    markers[IMPORT_MARKER] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "imported": stats["imported"]}
    _set_markers(db, markers)
    db.commit()
    return stats


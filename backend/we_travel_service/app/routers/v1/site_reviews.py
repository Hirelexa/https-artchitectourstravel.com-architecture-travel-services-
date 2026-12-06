import re
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List, Optional

from ...config import settings
from ...db_config import get_db
from ... import schemas
from ...crud import SiteReviewCRUD
from ...middleware.auth import get_current_user, get_optional_user, require_staff
from ...models import User
from ...realtime.publisher import enqueue_and_broadcast
from ...utils.google_reviews import fetch_google_reviews, fetch_google_summary, google_status

router = APIRouter()

# "Don't show outdated reviews when newer ones exist" (client feedback 02/12
# §1.1): with REVIEWS_MAX_AGE_YEARS set, older reviews are hidden only if at
# least this many newer ones remain — the cut-off never empties the section.
MIN_RECENT_REVIEWS = 3
_MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July",
                "August", "September", "October", "November", "December")


def _site_review_event_payload(review) -> dict:
    return {
        "id": review.id,
        "trip_title": review.trip_title,
        "month": review.month,
        "year": review.year,
    }


# Public — the trips website fetches these unauthenticated: the reviews entered
# in Admin → Content → Reviews merged with live Google reviews when Google is
# configured (utils/google_reviews.py: Business Profile API = all reviews,
# Places API = max 5–10).
def _review_dict(r) -> dict:
    return {
        "id": r.id,
        "trip_title": r.trip_title,
        "month": r.month,
        "year": r.year,
        "content": r.content,
        "created_at": r.created_at,
        "author_name": r.author_name,
        "rating": r.rating,
        "location": r.location,
        "trip_slug": r.trip_slug,
        "photo_url": r.photo_url,
        "sort_order": r.sort_order or 0,
        "is_active": r.is_active is not False,
        "source": "manual",
    }


@router.get("", response_model=List[schemas.SiteReviewResponse])
def list_site_reviews(
    skip: int = 0,
    limit: int = 500,
    lang: Optional[str] = None,
    include_inactive: bool = False,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_optional_user),
):
    """Reviews carousel (client feedback 02/11 #14, 02/12 §1.1–1.2): the
    active reviews entered in Admin → Content → Reviews and the live Google
    reviews (when configured) as ONE list, no cap.

    Order (Admin → Company & email settings → Reviews order):
    * "newest" (default) — everything by the real review date, newest first:
      Google reviews by their Google timestamp, admin reviews by their month /
      year (start of that month, so a verified review of the same month comes
      first; reviews without a date last). With REVIEWS_MAX_AGE_YEARS > 0,
      reviews older than that are dropped when ≥ MIN_RECENT_REVIEWS newer ones
      remain.
    * "manual" — the admin's drag-and-drop order, then Google reviews newest
      first (they can't be reordered in the admin).

    Google reviews carry ``source: "google"``, their date as ``created_at`` and
    as ``month`` / ``year`` (English month name, like the admin's own); dates
    order the list but the trips website no longer displays them (client
    06/12: "travel reviews without dates"). A Google review whose text is
    already one of the admin's reviews is not shown twice. ``include_inactive=true`` (admin list)
    returns the stored reviews only, hidden ones included, without Google."""
    include_inactive = include_inactive and viewer is not None  # hidden reviews: admin only
    reviews = SiteReviewCRUD.get_all(db, skip=skip, limit=limit, include_inactive=include_inactive)
    out = [_review_dict(r) for r in reviews]
    if include_inactive:
        return out
    from ...site_settings import get_setting

    review_settings = get_setting(db, "reviews")
    manual_order = review_settings.get("order") == "manual"
    # A Google review the admin also typed in (same text) is shown once — the
    # admin's copy, which carries the trip; very short texts are never merged.
    known = {key for key in (_text_key(r["content"]) for r in out) if len(key) >= 30}
    google = [
        g for g in (_google_review_dict(r) for r in (fetch_google_reviews() or []))
        if _text_key(g["content"]) not in known
    ]
    # Always read: it also gives the trips copies of the Japan reviews their
    # author names (stored only on the tours copies). Client 06/12: the Tours
    # testimonials themselves are listed only when the admin turns them on
    # (Company & email settings → Reviews) — travel reviews only by default.
    tour_rows = _tour_reviews(db, out)
    tours = tour_rows if review_settings.get("showTourReviews") is True else []
    extra = sorted(google + tours, key=_review_date_key, reverse=True)
    if manual_order:
        merged = out + extra
    else:
        merged = _drop_outdated(sorted(out + extra, key=_review_date_key, reverse=True))
    if lang:  # admin reviews only — Google reviews stay in the reviewer's words
        from ...utils.translator import translate_text
        for data in merged:
            if data["source"] == "manual":
                data["trip_title"] = translate_text(db, data["trip_title"], lang)
                data["month"] = translate_text(db, data["month"], lang)
                data["content"] = translate_text(db, data["content"], lang)
    return merged


def _google_review_dict(r: dict) -> dict:
    stamp = r.get("created_at")
    when = datetime.fromtimestamp(stamp, tz=timezone.utc) if stamp else None
    return {
        "id": r["id"],
        "trip_title": None,
        "month": _MONTH_NAMES[when.month - 1] if when else None,
        "year": when.year if when else None,
        "content": r["content"],
        # The review's own date (schema needs a value: undated → now, but the
        # sort key below treats it as undated).
        "created_at": when or datetime.now(timezone.utc),
        "author_name": r.get("author_name"),
        "rating": r.get("rating"),
        "location": None,
        "trip_slug": None,
        "photo_url": None,
        "sort_order": 0,
        "is_active": True,
        "source": "google",
    }


def _text_key(text: Optional[str]) -> str:
    return re.sub(r"[\W_]+", " ", (text or "").lower()).strip()[:160]


def _ascii_key(text: Optional[str]) -> str:
    """Duplicate key that ignores accents and damaged characters (the trips
    copies of some reviews have "�" where the tours copies have "é")."""
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())[:80]


def _tour_reviews(db: Session, trips_reviews: list) -> list:
    """Client decision 03/12: the testimonials entered for the Tours site
    (Admin → Tours content → Reviews, table tours.reviews) are shown in the
    trips Reviews section too — real reviews, newer than the trips ones.

    They have no review date, only the date they were entered: that date is
    used to order them but never shown (``month`` / ``year`` stay empty).
    A testimonial that is also one of the trips reviews is shown once (the
    trips copy); when that copy has no author, the tours copy's name is used.
    Listed only when Admin → Company & email settings → Reviews turns them on
    (``showTourReviews``, off since the client's 06/12 request "display only
    travel reviews"); the author names are copied to the trips copies either
    way."""
    from sqlalchemy import text as sql

    try:
        rows = db.execute(sql(
            "SELECT id, context_type, context_location, author_name, body, created_at "
            "FROM tours.reviews ORDER BY created_at DESC, id DESC"
        )).fetchall()
    except Exception:  # noqa: BLE001 — no tours schema (tests / SQLite): trips reviews only
        db.rollback()
        return []
    by_key = {_ascii_key(r["content"]): r for r in trips_reviews if len(_ascii_key(r["content"])) >= 30}
    out = []
    for row in rows:
        body = (row.body or "").strip()
        if not body:
            continue
        twin = by_key.get(_ascii_key(body))
        if twin is not None:
            if not (twin.get("author_name") or "").strip() and (row.author_name or "").strip():
                twin["author_name"] = row.author_name.strip()
            continue
        context = " · ".join(p for p in ((row.context_type or "").strip(), (row.context_location or "").strip()) if p)
        entered = row.created_at
        if isinstance(entered, str):  # raw SQL on SQLite returns text
            try:
                entered = datetime.fromisoformat(entered.replace("Z", "+00:00"))
            except ValueError:
                entered = None
        if entered is not None and entered.tzinfo is None:
            entered = entered.replace(tzinfo=timezone.utc)
        out.append({
            "id": f"tours-{row.id}",
            "trip_title": context or None,
            "month": None,
            "year": None,
            "content": body,
            "created_at": entered or datetime.now(timezone.utc),
            "author_name": (row.author_name or "").strip() or None,
            "rating": None,
            "location": None,
            "trip_slug": None,
            "photo_url": None,
            "sort_order": 0,
            "is_active": True,
            "source": "tours",
        })
    return out


def _drop_outdated(rows: list) -> list:
    years = settings.REVIEWS_MAX_AGE_YEARS or 0
    if years <= 0:
        return rows
    cutoff = time.time() - years * 365.25 * 86400
    recent = [r for r in rows if _review_date_key(r)[0] >= cutoff]
    return recent if len(recent) >= MIN_RECENT_REVIEWS else rows


_MONTHS = {
    m: i for i, names in enumerate([
        ("january", "jan", "enero", "ene", "janvier", "janv", "gener"),
        ("february", "feb", "febrero", "février", "fevrier", "févr", "febrer"),
        ("march", "mar", "marzo", "mars", "març"),
        ("april", "apr", "abril", "avril", "avr"),
        ("may", "mayo", "mai", "maig"),
        ("june", "jun", "junio", "juin", "juny"),
        ("july", "jul", "julio", "juillet", "juil", "juliol"),
        ("august", "aug", "agosto", "ago", "août", "aout", "agost"),
        ("september", "sep", "sept", "septiembre", "septembre", "setembre"),
        ("october", "oct", "octubre", "octobre"),
        ("november", "nov", "noviembre", "novembre"),
        ("december", "dec", "diciembre", "dic", "décembre", "decembre", "desembre"),
    ], start=1) for m in names
}


def _review_date_key(review: dict):
    """(review date, entry date) as epoch seconds for "newest first".

    Google reviews: their exact Google timestamp. Admin reviews: the first day
    of their month / year (January when only the year is known). Unknown
    dates sort last; ties keep the entry date (newest entered first)."""
    created = review.get("created_at")
    stamp = created.timestamp() if hasattr(created, "timestamp") else 0.0
    year = int(review.get("year") or 0)
    if review.get("source") == "google":
        return (stamp if year else float("-inf"), stamp)
    if review.get("source") == "tours":  # no review date: the date it was entered
        return (stamp, stamp)
    if year <= 0:
        return (float("-inf"), stamp)
    month = _MONTHS.get(str(review.get("month") or "").strip().lower().rstrip("."), 0) or 1
    try:
        when = datetime(year, month, 1, tzinfo=timezone.utc).timestamp()
    except (ValueError, OverflowError, OSError):
        when = float("-inf")
    return (when, stamp)


@router.get("/summary")
def site_reviews_summary(db: Session = Depends(get_db)):
    """Google rating, total number of reviews and listing link for the Reviews
    box (client feedback 27/10 #6.3, 02/12 §1.2). Live from the same Google
    source as the reviews list (Business Profile API, else Places API; cached)
    when configured — Google's real total, rating-only reviews included;
    otherwise the figures entered in Admin → Content → About page → "Google
    reviews box". ``api`` says which Google API answered (null for manual)."""
    from ... import models

    live = fetch_google_summary()
    manual = _manual_summary(db, models)
    if live and live.get("total"):
        return {
            "rating": live.get("rating"),
            "total": live.get("total"),
            # The admin's link (e.g. the profile's review page) wins over the
            # generic Maps link; Business Profile returns no link at all.
            "url": manual["url"] or live.get("url") or _DEFAULT_GOOGLE_URL,
            "source": "google",
            "api": live.get("api"),
        }
    return {
        "rating": manual["rating"],
        "total": manual["total"],
        "url": manual["url"] or _DEFAULT_GOOGLE_URL,
        "source": "manual" if (manual["rating"] or manual["total"]) else "none",
        "api": None,
    }


_DEFAULT_GOOGLE_URL = "https://www.google.com/maps/search/?api=1&query=Artchitectours"


@router.get("/google-status")
def site_reviews_google_status(current_user: User = Depends(require_staff)):
    """Admin: is Google connected, which API is live, how many reviews it
    returned and the last error (Admin → Content → Reviews)."""
    return google_status()


def _manual_summary(db: Session, models) -> dict:
    """Admin → Content → About page → "Google reviews box" figures."""
    try:
        row = (
            db.query(models.CmsSection)
            .join(models.CmsPage, models.CmsPage.id == models.CmsSection.page_id)
            .filter(models.CmsPage.slug == "about", models.CmsSection.section_key == "reviews_summary")
            .first()
        )
    except Exception:  # noqa: BLE001 — CMS tables unavailable: no manual figures
        db.rollback()
        row = None
    rating = total = url = None
    if row is not None:
        try:
            rating = float(str(row.title or "").replace(",", ".")) if (row.title or "").strip() else None
        except ValueError:
            rating = None
        digits = "".join(ch for ch in str(row.subtitle or "") if ch.isdigit())
        total = int(digits) if digits else None
        url = (row.body or "").strip() or None
    return {"rating": rating, "total": total, "url": url}


@router.post("/bulk")
def bulk_create_site_reviews(
    payload: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Import many reviews at once (e.g. from the client's Word document)."""
    items = payload.get("reviews") or []
    created = 0
    order = SiteReviewCRUD.next_sort_order(db)
    for item in items:
        try:
            data = schemas.SiteReviewCreate(**item).model_dump()
        except Exception:  # noqa: BLE001 — skip malformed rows, import the rest
            continue
        if not (data.get("content") or "").strip():
            continue
        if data.get("sort_order") is None:
            data["sort_order"] = order
            order += 1
        SiteReviewCRUD.create(db, data)
        created += 1
    if created:
        enqueue_and_broadcast(db, "review.created", {"bulk": created})
    return {"created": created}


@router.put("/reorder")
def reorder_site_reviews(
    payload: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ids = [str(i) for i in (payload.get("ids") or []) if i]
    SiteReviewCRUD.reorder(db, ids)
    enqueue_and_broadcast(db, "review.updated", {"reordered": len(ids)})
    return {"ok": True}


# CRM-only — managed from the Content page.
@router.post("", response_model=schemas.SiteReviewResponse, status_code=201)
def create_site_review(
    data: schemas.SiteReviewCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    values = data.model_dump()
    if values.get("sort_order") is None:
        values["sort_order"] = SiteReviewCRUD.next_sort_order(db)
    review = SiteReviewCRUD.create(db, values)
    enqueue_and_broadcast(db, "review.created", _site_review_event_payload(review))
    return _review_dict(review)


@router.put("/{review_id}", response_model=schemas.SiteReviewResponse)
def update_site_review(
    review_id: str,
    data: schemas.SiteReviewUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    review = SiteReviewCRUD.get_by_id(db, review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    # exclude_unset (not exclude_none) so optional fields — photo, rating,
    # location — can be cleared from the admin form.
    review = SiteReviewCRUD.update(db, review, data.model_dump(exclude_unset=True))
    enqueue_and_broadcast(db, "review.updated", _site_review_event_payload(review))
    return _review_dict(review)


@router.delete("/{review_id}", status_code=204)
def delete_site_review(
    review_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    review = SiteReviewCRUD.get_by_id(db, review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    deleted_id = review.id
    SiteReviewCRUD.delete(db, review)
    enqueue_and_broadcast(db, "review.deleted", {"id": deleted_id})

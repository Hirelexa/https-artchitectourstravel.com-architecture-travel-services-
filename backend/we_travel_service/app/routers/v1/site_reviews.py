from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List, Optional

from ...db_config import get_db
from ... import schemas
from ...crud import SiteReviewCRUD
from ...middleware.auth import get_current_user, get_optional_user
from ...models import User
from ...realtime.publisher import enqueue_and_broadcast
from ...utils.google_reviews import fetch_google_reviews

router = APIRouter()


def _site_review_event_payload(review) -> dict:
    return {
        "id": review.id,
        "trip_title": review.trip_title,
        "month": review.month,
        "year": review.year,
    }


# Public — the trips website fetches these unauthenticated. Prefers live
# Google reviews (see utils/google_reviews.py) when GOOGLE_PLACES_API_KEY /
# GOOGLE_PLACE_ID are configured; otherwise falls back to the manually
# entered SiteReview list below, exactly as before.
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
    """Reviews carousel (client feedback 02/11 #14): the reviews entered in
    Admin → Content → Reviews (active ones, in the admin's order), followed by
    live Google reviews when GOOGLE_PLACES_API_KEY / GOOGLE_PLACE_ID are set.
    ``include_inactive=true`` (admin list) also returns hidden reviews and
    skips Google/translation."""
    include_inactive = include_inactive and viewer is not None  # hidden reviews: admin only
    reviews = SiteReviewCRUD.get_all(db, skip=skip, limit=limit, include_inactive=include_inactive)
    out = [_review_dict(r) for r in reviews]
    if include_inactive:
        return out
    # Website order (Admin → Company & email settings → Reviews order):
    # newest first by review date (default) or the admin's manual order.
    from ...site_settings import get_setting

    if get_setting(db, "reviews").get("order") != "manual":
        out.sort(key=_review_date_key, reverse=True)
    if lang:
        from ...utils.translator import translate_text
        for data in out:
            data["trip_title"] = translate_text(db, data["trip_title"], lang)
            data["month"] = translate_text(db, data["month"], lang)
            data["content"] = translate_text(db, data["content"], lang)
    google_reviews = fetch_google_reviews()
    if google_reviews:
        from datetime import datetime, timezone
        for i, r in enumerate(google_reviews):
            created_at = (
                datetime.fromtimestamp(r["created_at"], tz=timezone.utc)
                if r.get("created_at")
                else datetime.now(timezone.utc)
            )
            out.append({
                "id": f"google-{i}",
                "trip_title": None,
                "month": None,
                "year": None,
                "content": r["content"],
                "created_at": created_at,
                "author_name": r["author_name"],
                "rating": r.get("rating"),
                "source": "google",
            })
    return out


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
    """(year, month, created) for "newest first"; unknown dates sort last."""
    year = review.get("year") or 0
    month = _MONTHS.get(str(review.get("month") or "").strip().lower().rstrip("."), 0)
    created = review.get("created_at")
    stamp = created.timestamp() if hasattr(created, "timestamp") else 0
    return (int(year or 0), month, stamp)


@router.get("/summary")
def site_reviews_summary(db: Session = Depends(get_db)):
    """Google rating, total number of reviews and listing link for the Reviews
    box (client feedback 27/10 #6.3). Live from Google Places (cached daily)
    when GOOGLE_PLACES_API_KEY / GOOGLE_PLACE_ID are set; otherwise the figures
    entered in Admin → Content → About page → "Google reviews box"."""
    from ...utils.google_reviews import fetch_google_summary
    from ... import models

    live = fetch_google_summary()
    if live and live.get("total"):
        return {**live, "source": "google"}
    row = (
        db.query(models.CmsSection)
        .join(models.CmsPage, models.CmsPage.id == models.CmsSection.page_id)
        .filter(models.CmsPage.slug == "about", models.CmsSection.section_key == "reviews_summary")
        .first()
    )
    rating = total = url = None
    if row is not None:
        try:
            rating = float(str(row.title or "").replace(",", ".")) if (row.title or "").strip() else None
        except ValueError:
            rating = None
        digits = "".join(ch for ch in str(row.subtitle or "") if ch.isdigit())
        total = int(digits) if digits else None
        url = (row.body or "").strip() or None
    return {
        "rating": rating,
        "total": total,
        "url": url or "https://www.google.com/maps/search/?api=1&query=Artchitectours",
        "source": "manual" if (rating or total) else "none",
    }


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

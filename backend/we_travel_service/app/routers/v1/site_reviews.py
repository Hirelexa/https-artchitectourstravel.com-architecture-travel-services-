from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List, Optional

from ...db_config import get_db
from ... import schemas
from ...crud import SiteReviewCRUD
from ...middleware.auth import get_current_user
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
@router.get("", response_model=List[schemas.SiteReviewResponse])
def list_site_reviews(skip: int = 0, limit: int = 200, lang: Optional[str] = None, db: Session = Depends(get_db)):
    google_reviews = fetch_google_reviews()
    if google_reviews is not None:
        from datetime import datetime, timezone
        out = []
        for i, r in enumerate(google_reviews[skip: skip + limit]):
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
            })
        return out

    reviews = SiteReviewCRUD.get_all(db, skip=skip, limit=limit)
    out = []
    for r in reviews:
        data = {
            "id": r.id,
            "trip_title": r.trip_title,
            "month": r.month,
            "year": r.year,
            "content": r.content,
            "created_at": r.created_at,
        }
        if lang:
            from ...utils.translator import translate_text
            data["trip_title"] = translate_text(db, data["trip_title"], lang)
            data["month"] = translate_text(db, data["month"], lang)
            data["content"] = translate_text(db, data["content"], lang)
        out.append(data)
    return out



# CRM-only — managed from the Content page.
@router.post("", response_model=schemas.SiteReviewResponse, status_code=201)
def create_site_review(
    data: schemas.SiteReviewCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    review = SiteReviewCRUD.create(db, data.model_dump())
    enqueue_and_broadcast(db, "review.created", _site_review_event_payload(review))
    return review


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
    review = SiteReviewCRUD.update(db, review, data.model_dump(exclude_none=True))
    enqueue_and_broadcast(db, "review.updated", _site_review_event_payload(review))
    return review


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

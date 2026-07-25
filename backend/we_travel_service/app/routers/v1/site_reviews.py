from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from ...db_config import get_db
from ... import schemas
from ...crud import SiteReviewCRUD
from ...middleware.auth import get_current_user
from ...models import User

router = APIRouter()


# Public — the trips website fetches these unauthenticated.
@router.get("", response_model=List[schemas.SiteReviewResponse])
def list_site_reviews(skip: int = 0, limit: int = 200, db: Session = Depends(get_db)):
    return SiteReviewCRUD.get_all(db, skip=skip, limit=limit)


# CRM-only — managed from the Content page.
@router.post("", response_model=schemas.SiteReviewResponse, status_code=201)
def create_site_review(
    data: schemas.SiteReviewCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return SiteReviewCRUD.create(db, data.model_dump())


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
    return SiteReviewCRUD.update(db, review, data.model_dump(exclude_none=True))


@router.delete("/{review_id}", status_code=204)
def delete_site_review(
    review_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    review = SiteReviewCRUD.get_by_id(db, review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    SiteReviewCRUD.delete(db, review)

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas, crud, segments_engine
from ...middleware.auth import get_current_user, require_admin, CurrentUser

router = APIRouter()


# ════════════════════════════════════════
#  PREDEFINED
# ════════════════════════════════════════
@router.get("/predefined", response_model=List[schemas.PredefinedSegmentResponse])
def list_predefined_segments(
    db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)
):
    result = []
    for meta in segments_engine.PREDEFINED_SEGMENTS:
        q = segments_engine.resolve_predefined_segment(db, meta["key"])
        count = q.count() if q is not None else 0
        result.append(
            schemas.PredefinedSegmentResponse(
                key=meta["key"],
                name=meta["name"],
                category=meta["category"],
                description=meta["description"],
                contact_count=count,
            )
        )
    return result


@router.get("/predefined/{key}", response_model=schemas.PredefinedSegmentResponse)
def get_predefined_segment(
    key: str,
    campaign_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    meta = next((m for m in segments_engine.PREDEFINED_SEGMENTS if m["key"] == key), None)
    if not meta:
        raise HTTPException(status_code=404, detail="Predefined segment not found")
    q = segments_engine.resolve_predefined_segment(db, key, campaign_id=campaign_id)
    return schemas.PredefinedSegmentResponse(
        key=meta["key"],
        name=meta["name"],
        category=meta["category"],
        description=meta["description"],
        contact_count=q.count() if q is not None else 0,
    )


@router.get("/predefined/{key}/contacts", response_model=List[schemas.ContactResponse])
def get_predefined_segment_contacts(
    key: str,
    campaign_id: Optional[str] = None,
    limit: int = 200,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    q = segments_engine.resolve_predefined_segment(db, key, campaign_id=campaign_id)
    if q is None:
        raise HTTPException(status_code=404, detail="Predefined segment not found")
    return q.limit(limit).all()


# ════════════════════════════════════════
#  CUSTOM SEGMENTS
# ════════════════════════════════════════
def _to_segment_response(db: Session, obj: object) -> schemas.SegmentResponse:
    item = schemas.SegmentResponse.model_validate(obj)
    try:
        item.contact_count = segments_engine.count_custom_segment_contacts(db, obj)
    except ValueError as e:
        # A segment can hold criteria written before the current field/operator
        # allowlist existed (e.g. seed data using a since-removed operator like
        # "within_days") — that must never break the whole segments list.
        print(f"[Segments] Segment {obj.id} ('{obj.name}') has invalid/legacy criteria, showing count=0: {e}")
        item.contact_count = 0
    return item


@router.get("/fields", response_model=List[str])
def list_segment_fields(current_user: CurrentUser = Depends(get_current_user)):
    """The field names a segment condition may reference — lets the admin UI
    build its condition-builder dropdown from the backend's real allowlist
    instead of hardcoding a (necessarily narrower, driftable) copy of it."""
    return segments_engine.allowed_segment_fields()


@router.get("", response_model=List[schemas.SegmentResponse])
def list_segments(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return [_to_segment_response(db, s) for s in crud.SegmentCRUD.get_all(db)]


@router.post("", response_model=schemas.SegmentResponse, status_code=201)
def create_segment(
    data: schemas.SegmentCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    obj = crud.SegmentCRUD.create(db, data, created_by=current_user.id)
    return _to_segment_response(db, obj)


@router.put("/{segment_id}", response_model=schemas.SegmentResponse)
def update_segment(
    segment_id: str,
    data: schemas.SegmentUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    obj = crud.SegmentCRUD.update(db, segment_id, data)
    if not obj:
        raise HTTPException(status_code=404, detail="Segment not found")
    return _to_segment_response(db, obj)


@router.delete("/{segment_id}", status_code=204)
def delete_segment(
    segment_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    if not crud.SegmentCRUD.delete(db, segment_id):
        raise HTTPException(status_code=404, detail="Segment not found")


@router.get("/{segment_id}/contacts", response_model=List[schemas.ContactResponse])
def get_segment_contacts(
    segment_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)
):
    obj = crud.SegmentCRUD.get_by_id(db, segment_id)
    if not obj:
        raise HTTPException(status_code=404, detail="Segment not found")
    try:
        return segments_engine.resolve_custom_segment_contacts(db, obj)
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=f"This segment's saved criteria is no longer valid ({e}) — edit or recreate the segment.",
        )

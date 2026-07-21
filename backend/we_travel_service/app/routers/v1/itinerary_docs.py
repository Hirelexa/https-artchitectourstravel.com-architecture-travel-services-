from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Optional

from ...db_config import get_db
from ... import schemas
from ...crud import ItineraryDocCRUD
from ...middleware.auth import get_current_user
from ...models import User

router = APIRouter()


def _fmt(doc) -> dict:
    owner = doc.owner
    owner_name = owner.full_name if owner else None
    if owner_name:
        initial = owner_name[0].upper()
    elif owner:
        initial = owner.email[0].upper()
    else:
        initial = "?"
    return {
        "id": doc.id,
        "name": doc.name,
        "customer_name": doc.customer_name,
        "status": doc.status.value if hasattr(doc.status, "value") else doc.status,
        "owner_id": doc.owner_id,
        "owner_name": owner_name,
        "owner_initial": initial,
        "start_date": doc.start_date.isoformat() if doc.start_date else None,
        "end_date": doc.end_date.isoformat() if doc.end_date else None,
        "category": doc.category,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
    }


@router.get("")
def list_docs(
    search: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    skip: int = 0,
    limit: int = 200,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    docs = ItineraryDocCRUD.get_all(
        db, category=category, status=status, search=search, skip=skip, limit=limit
    )
    return [_fmt(d) for d in docs]


@router.post("", status_code=201)
def create_doc(
    data: schemas.ItineraryDocCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    doc = ItineraryDocCRUD.create(db, data.model_dump(), current_user.id)
    return _fmt(doc)


@router.get("/{doc_id}")
def get_doc(
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    doc = ItineraryDocCRUD.get_by_id(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Itinerary not found")
    return _fmt(doc)


@router.put("/{doc_id}")
def update_doc(
    doc_id: str,
    data: schemas.ItineraryDocUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    doc = ItineraryDocCRUD.get_by_id(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Itinerary not found")
    doc = ItineraryDocCRUD.update(db, doc, data.model_dump(exclude_none=True))
    return _fmt(doc)


@router.delete("/{doc_id}", status_code=204)
def delete_doc(
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    doc = ItineraryDocCRUD.get_by_id(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Itinerary not found")
    ItineraryDocCRUD.delete(db, doc)


@router.post("/{doc_id}/duplicate", status_code=201)
def duplicate_doc(
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    doc = ItineraryDocCRUD.get_by_id(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Itinerary not found")
    new_doc = ItineraryDocCRUD.duplicate(db, doc)
    return _fmt(new_doc)

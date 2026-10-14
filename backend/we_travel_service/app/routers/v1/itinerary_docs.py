from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Optional

from ...db_config import get_db
from ... import schemas
from ...crud import ItineraryDocCRUD
from ...middleware.auth import get_current_user, get_optional_user
from ...models import User

router = APIRouter()


def _fmt(db: Session, doc, lang: Optional[str] = None) -> dict:
    owner = doc.owner
    owner_name = owner.full_name if owner else None
    if owner_name:
        initial = owner_name[0].upper()
    elif owner:
        initial = owner.email[0].upper()
    else:
        initial = "?"
    raw_status = doc.status.value if hasattr(doc.status, "value") else str(doc.status or "Draft")
    status_str = raw_status.capitalize() if raw_status else "Draft"
    item = {
        "id": doc.id,
        "name": doc.name,
        "customer_name": doc.customer_name,
        "status": status_str,
        "owner_id": doc.owner_id,
        "owner_name": owner_name,
        "owner_initial": initial,
        "start_date": doc.start_date.isoformat() if doc.start_date else None,
        "end_date": doc.end_date.isoformat() if doc.end_date else None,
        "description": doc.description,
        "customer_email": doc.customer_email,
        "category": doc.category,
        "trip_id": getattr(doc, "trip_id", None),
        "currency": getattr(doc, "currency", "EUR") or "EUR",
        "feedback_data": getattr(doc, "feedback_data", None),
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
    }
    if lang:
        from ...utils.translator import translate_itinerary_doc
        item = translate_itinerary_doc(db, item, lang)
    return item


@router.get("")
def list_docs(
    search: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    skip: int = 0,
    limit: int = 200,
    lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    docs = ItineraryDocCRUD.get_all(
        db, category=category, status=status, search=search, skip=skip, limit=limit
    )
    return [_fmt(db, d, lang) for d in docs]


@router.post("", status_code=201)
def create_doc(
    data: schemas.ItineraryDocCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    doc = ItineraryDocCRUD.create(db, data.model_dump(), current_user.id)
    if doc.status == "Shared" and doc.customer_email:
        try:
            from ...services import EmailService
            subject = f"Your Itinerary: {doc.name} is ready for approval"
            body = f"""
            <html>
            <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6;">
              <h2 style="color: #0EA5B7;">Hello {doc.customer_name or 'Traveler'},</h2>
              <p>We have created a travel itinerary proposal for you! Here are the details:</p>
              <div style="background-color: #F9FAFB; border: 1px solid #E5E7EB; border-radius: 8px; padding: 20px; margin: 20px 0;">
                <h3 style="margin-top: 0; color: #111827;">{doc.name}</h3>
                <p style="font-weight: bold; color: #F97316;">Status: Ready for Approval</p>
                <div style="white-space: pre-wrap; font-size: 14px; color: #4B5563;">
                  {doc.description or 'No content details provided yet.'}
                </div>
              </div>
              <p>Please review these details and let us know if you approve this draft or if you would like any modifications!</p>
              <p>Warm regards,<br/><strong>Artchitectours Travel Team</strong></p>
            </body>
            </html>
            """
            EmailService._send(to=doc.customer_email, subject=subject, body=body)
        except Exception as e:
            print(f"Failed to send email notification during creation: {e}")
    return _fmt(db, doc)


@router.get("/{doc_id}")
def get_doc(
    doc_id: str,
    lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    doc = ItineraryDocCRUD.get_by_id(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Itinerary not found")
    return _fmt(db, doc, lang)


@router.post("/{doc_id}/feedback")
def add_feedback(
    doc_id: str,
    feedback_item: dict,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    doc = ItineraryDocCRUD.get_by_id(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Itinerary not found")
    import json
    fb = []
    if doc.feedback_data:
        try:
            fb = json.loads(doc.feedback_data) if isinstance(doc.feedback_data, str) else doc.feedback_data
            if not isinstance(fb, list):
                fb = []
        except Exception:
            fb = []
    fb.insert(0, feedback_item)
    doc.feedback_data = json.dumps(fb)
    db.commit()
    db.refresh(doc)
    return {"status": "ok", "feedback": fb}


@router.put("/{doc_id}")
def update_doc(
    doc_id: str,
    data: schemas.ItineraryDocUpdate,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    doc = ItineraryDocCRUD.get_by_id(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Itinerary not found")
    
    update_data = data.model_dump(exclude_none=True)
    if not current_user:
        # Public clients can update feedback_data only
        if set(update_data.keys()) <= {"feedback_data"}:
            doc = ItineraryDocCRUD.update(db, doc, update_data)
            return _fmt(db, doc)
        raise HTTPException(status_code=401, detail="Authentication required to modify itinerary")

    old_status = doc.status
    doc = ItineraryDocCRUD.update(db, doc, update_data)
    
    status_changed_to_shared = (doc.status == "Shared" and old_status != "Shared")
    if (status_changed_to_shared or (doc.status == "Shared" and data.customer_email)) and doc.customer_email:
        try:
            from ...services import EmailService
            subject = f"Your Itinerary: {doc.name} is ready for approval"
            body = f"""
            <html>
            <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6;">
              <h2 style="color: #0EA5B7;">Hello {doc.customer_name or 'Traveler'},</h2>
              <p>We have updated/shared a travel itinerary proposal for you! Here are the details:</p>
              <div style="background-color: #F9FAFB; border: 1px solid #E5E7EB; border-radius: 8px; padding: 20px; margin: 20px 0;">
                <h3 style="margin-top: 0; color: #111827;">{doc.name}</h3>
                <p style="font-weight: bold; color: #F97316;">Status: Ready for Approval</p>
                <div style="white-space: pre-wrap; font-size: 14px; color: #4B5563;">
                  {doc.description or 'No content details provided yet.'}
                </div>
              </div>
              <p>Please review these details and let us know if you approve this draft or if you would like any modifications!</p>
              <p>Warm regards,<br/><strong>Artchitectours Travel Team</strong></p>
            </body>
            </html>
            """
            EmailService._send(to=doc.customer_email, subject=subject, body=body)
        except Exception as e:
            print(f"Failed to send email notification during update: {e}")
            
    return _fmt(db, doc)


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
    return _fmt(db, new_doc)

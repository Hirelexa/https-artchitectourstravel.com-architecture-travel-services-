"""Unauthenticated endpoints — called from the public tours/trips sites
(architectural-canvas, artchitectours-grid-journey), which have no admin
JWT to present. Kept intentionally narrow: just newsletter opt-in."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from pydantic import BaseModel, EmailStr
from typing import Optional

from ...db_config import get_db
from ... import crud, models

router = APIRouter()


class PublicSubscribeRequest(BaseModel):
    email: EmailStr
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    source: Optional[str] = None


@router.post("/subscribe", status_code=201)
def public_subscribe(data: PublicSubscribeRequest, db: Session = Depends(get_db)):
    existing = crud.ContactCRUD.get_by_email(db, data.email)
    if existing:
        if existing.status != models.ContactStatus.SUBSCRIBED:
            existing.status = models.ContactStatus.SUBSCRIBED
            existing.unsubscribed_at = None
            db.commit()
        return {"subscribed": True, "contact_id": existing.id}

    contact = models.Contact(
        email=data.email,
        first_name=data.first_name,
        last_name=data.last_name,
        status=models.ContactStatus.SUBSCRIBED,
        attributes={"source": data.source} if data.source else {},
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return {"subscribed": True, "contact_id": contact.id}

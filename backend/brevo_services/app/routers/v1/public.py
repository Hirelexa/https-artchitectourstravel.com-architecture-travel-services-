"""Unauthenticated endpoints — called from the public tours/trips sites
(architectural-canvas, artchitectours-grid-journey), which have no admin
JWT to present."""
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import crud, models, automation_bus
from ...identity import resolve_or_create_contact, save_form_data
from ...rate_limit import check_rate_limit
from ...tracking_tokens import read_unsubscribe_token

router = APIRouter()


class PublicSubscribeRequest(BaseModel):
    email: EmailStr
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    source: Optional[str] = None


@router.post("/subscribe", status_code=201)
def public_subscribe(data: PublicSubscribeRequest, request: Request, db: Session = Depends(get_db)):
    check_rate_limit(request, key_suffix="subscribe")
    # cf261126 contact-data: an explicit newsletter signup is consent, so it is
    # recorded properly (marketing_opt_in, consent_at/source, activity row)
    # through identity.py instead of only flipping the status. Existing data
    # is never overwritten with blanks.
    resolved = resolve_or_create_contact(
        db, data.email,
        first_name=data.first_name or None,
        last_name=data.last_name or None,
        source=data.source or "Website",
        marketing_opt_in=True,
        consent_source=f"Newsletter signup ({data.source})" if data.source else "Newsletter signup",
        sync_we_travel=False,
    )
    save_form_data(db, resolved.contact, {}, source=data.source or "Website", keep_unknown=False)
    db.commit()
    return {"subscribed": True, "contact_id": resolved.contact.id}


class PublicContactSyncRequest(BaseModel):
    """Matches the payload artchitectours-grid-journey's syncContactToBrevo()
    already sends on every contact/newsletter form submission. That call
    targets POST /public/contacts — which never existed until this endpoint
    (confirmed missing during the architecture audit; the call has been
    failing silently since it's fire-and-forget). Does NOT imply marketing
    consent by itself — matches identity.py's rule that a contact/inquiry
    sync is not an opt-in event."""
    email: EmailStr
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    source: Optional[str] = None


@router.post("/contacts", status_code=201)
def public_sync_contact(data: PublicContactSyncRequest, request: Request, db: Session = Depends(get_db)):
    check_rate_limit(request, key_suffix="contacts-sync", max_requests=20)
    resolved = resolve_or_create_contact(
        db, data.email,
        first_name=data.first_name, last_name=data.last_name, phone=data.phone,
        source=data.source or "Website", sync_we_travel=False,
    )
    db.commit()
    return {"contact_id": resolved.contact.id}


@router.get("/unsubscribe/{token}", response_class=HTMLResponse)
def unsubscribe(token: str, db: Session = Depends(get_db)):
    """Secure unsubscribe — the signed token identifies the contact (and
    optionally which campaign the link was sent from), never a raw
    guessable id. Deliberately excludes any mandatory transactional message
    path: unsubscribe only ever changes marketing_opt_in/status on
    brevo.contacts, which campaign/automation sends check but transactional
    sends (OTP, booking, payment, invoice) never do (plan Step 14/22)."""
    payload = read_unsubscribe_token(token)
    if not payload or not payload.get("c"):
        raise HTTPException(status_code=400, detail="Invalid or expired unsubscribe link")

    contact = db.query(models.Contact).filter(models.Contact.id == payload["c"]).first()
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")

    if contact.status != models.ContactStatus.UNSUBSCRIBED:
        contact.status = models.ContactStatus.UNSUBSCRIBED
        contact.marketing_opt_in = False
        contact.unsubscribed_at = datetime.now(timezone.utc)
        contact.unsubscribe_source = (
            f"Campaign link ({payload['campaign']})" if payload.get("campaign") else "Unsubscribe link"
        )
        if payload.get("campaign"):
            contact.unsubscribed_via_campaign_id = payload["campaign"]
        db.add(models.ContactActivity(
            contact_id=contact.id, event_type="unsubscribed",
            detail={"campaign_id": payload.get("campaign")},
        ))
        db.commit()

    return (
        "<html><body style='font-family:sans-serif;max-width:480px;margin:60px auto;text-align:center'>"
        "<h2>You've been unsubscribed</h2>"
        f"<p>{contact.email} will no longer receive marketing emails from us. "
        "You may still receive messages related to an existing booking or account.</p>"
        "</body></html>"
    )


class PublicFormSubmitRequest(BaseModel):
    data: Dict[str, Any] = Field(default_factory=dict)
    marketing_opt_in: bool = False


@router.post("/forms/{form_id}/submit", status_code=201)
def submit_form(
    form_id: str, payload: PublicFormSubmitRequest, request: Request, db: Session = Depends(get_db)
):
    """Public, native replacement for embedding a real Brevo form — validates
    against the form's own field config, resolves/creates the contact, adds
    them to the form's target list, and records the submission on the
    contact's activity timeline. Rate-limited per client IP per form."""
    check_rate_limit(request, key_suffix=f"form:{form_id}")

    form = db.query(models.Form).filter(models.Form.id == form_id).first()
    if not form:
        raise HTTPException(status_code=404, detail="Form not found")

    missing = [
        f.get("name") for f in (form.fields or [])
        if f.get("required") and not str(payload.data.get(f.get("name"), "")).strip()
    ]
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing required fields: {', '.join(missing)}")

    email = payload.data.get("email")
    if not email:
        raise HTTPException(status_code=400, detail="Form submission must include an 'email' field")

    resolved = resolve_or_create_contact(
        db, email,
        first_name=payload.data.get("first_name") or payload.data.get("firstName"),
        last_name=payload.data.get("last_name") or payload.data.get("lastName"),
        phone=payload.data.get("phone"),
        source=f"Form: {form.name}",
        marketing_opt_in=payload.marketing_opt_in,
        consent_source=f"Form: {form.name}" if payload.marketing_opt_in else None,
        sync_we_travel=False,
    )
    # cf261126 contact-data (B7): every submitted key is mapped through the
    # contact field dictionary (columns / typed attributes, merged, blanks
    # ignored). Keys not in the dictionary are kept as attributes and logged.
    # A consent checkbox inside the data can only grant consent, never revoke it.
    save_form_data(
        db, resolved.contact,
        {k: v for k, v in payload.data.items() if str(k).lower() != "email"},
        source=f"Form: {form.name}", context=f"Form: {form.name}",
    )

    if form.list_id:
        crud.ContactCRUD.add_to_list(db, resolved.contact.id, form.list_id)

    db.add(models.ContactActivity(
        contact_id=resolved.contact.id, event_type="form_submitted",
        detail={"form_id": form.id, "form_name": form.name},
    ))
    db.commit()

    automation_bus.emit(db, models.AutomationTriggerType.FORM_SUBMITTED, resolved.contact.id)

    return {"status": "ok", "message": form.success_message or "Thank you!", "contact_id": resolved.contact.id}

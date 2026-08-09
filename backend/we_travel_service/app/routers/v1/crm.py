from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from pydantic import BaseModel, EmailStr
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from ...config import settings
from sqlalchemy.orm import Session
from typing import List

from ...db_config import get_db
from ... import schemas, models
from ...crud import (
    ContactCRUD, PipelineStageCRUD, OpportunityCRUD,
    OpportunityTripCRUD, NoteCRUD, CRMTaskCRUD, ActivityLogCRUD,
    CRMCalendarEventCRUD,
)
from ...services import CRMService
from ...middleware.auth import get_current_user
from ...models import User
from ...realtime.bus import publish_local

router = APIRouter()


# ─── Contacts ────────────────────────────────────────────
@router.post("/contacts", response_model=schemas.ContactResponse, status_code=201)
def create_contact(
    data: schemas.ContactCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    contact = CRMService.create_contact(db, data)
    # Contacts are owned by we_travel — only a local broadcast is needed so other
    # admin users watching the contacts list see it appear instantly.
    publish_local("contact.created", {"id": contact.id, "email": contact.email})
    return contact


@router.get("/contacts", response_model=List[schemas.ContactResponse])
def list_contacts(
    skip: int = 0,
    limit: int = 100,
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    contacts = ContactCRUD.get_all(db, skip=skip, limit=limit)
    result = []
    for c in contacts:
        stats = ContactCRUD._booking_stats(db, c)
        row = schemas.ContactResponse.model_validate(c)
        row.trips_count = stats["trips_count"]
        row.total_booked = stats["total_booked"]
        row.last_booked_at = stats["last_booked_at"]
        if lang:
            from ...utils.translator import translate_text
            row.status = translate_text(db, row.status, lang)
            if row.source:
                row.source = translate_text(db, row.source, lang)
        result.append(row)
    return result


@router.get("/contacts/{contact_id}", response_model=schemas.ContactResponse)
def get_contact(
    contact_id: str,
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    contact = ContactCRUD.get_by_id(db, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    stats = ContactCRUD._booking_stats(db, contact)
    row = schemas.ContactResponse.model_validate(contact)
    row.trips_count = stats["trips_count"]
    row.total_booked = stats["total_booked"]
    row.last_booked_at = stats["last_booked_at"]
    if lang:
        from ...utils.translator import translate_text
        row.status = translate_text(db, row.status, lang)
        if row.source:
            row.source = translate_text(db, row.source, lang)
    return row


@router.put("/contacts/{contact_id}", response_model=schemas.ContactResponse)
def update_contact(
    contact_id: str,
    data: schemas.ContactUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    contact = ContactCRUD.get_by_id(db, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    return ContactCRUD.update(db, contact, data.model_dump(exclude_none=True))


@router.delete("/contacts/{contact_id}", status_code=204)
def delete_contact(
    contact_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    contact = ContactCRUD.get_by_id(db, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    ContactCRUD.delete(db, contact)


# ─── Lead Convert ────────────────────────────────────────
@router.post("/contacts/{contact_id}/convert", response_model=schemas.ContactResponse)
def convert_lead(
    contact_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return CRMService.convert_lead(db, contact_id)


# ─── Notes ───────────────────────────────────────────────
@router.post("/contacts/{contact_id}/notes", response_model=schemas.NoteResponse, status_code=201)
def add_note(
    contact_id: str,
    data: schemas.NoteCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return CRMService.add_note(db, contact_id, data.body, current_user.id)


@router.get("/contacts/{contact_id}/notes", response_model=List[schemas.NoteResponse])
def list_notes(
    contact_id: str,
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    notes = NoteCRUD.get_by_contact(db, contact_id)
    result = []
    for n in notes:
        row = schemas.NoteResponse.model_validate(n)
        if lang:
            from ...utils.translator import translate_text
            row.body = translate_text(db, row.body, lang)
        result.append(row)
    return result


# ─── CRM Tasks ───────────────────────────────────────────
@router.post("/contacts/{contact_id}/tasks", response_model=schemas.CRMTaskResponse, status_code=201)
def add_task(
    contact_id: str,
    data: schemas.CRMTaskCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return CRMService.add_task(db, contact_id, data)


@router.get("/contacts/{contact_id}/tasks", response_model=List[schemas.CRMTaskResponse])
def list_tasks(
    contact_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return CRMTaskCRUD.get_by_contact(db, contact_id)


# ─── Timeline ────────────────────────────────────────────
@router.get("/contacts/{contact_id}/timeline", response_model=List[schemas.ActivityLogResponse])
def get_timeline(
    contact_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return ActivityLogCRUD.get_by_contact(db, contact_id)


# ─── Pipeline Stages ─────────────────────────────────────
@router.post("/pipeline-stages", response_model=schemas.PipelineStageResponse, status_code=201)
def create_stage(
    data: schemas.PipelineStageCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return PipelineStageCRUD.create(db, data)


@router.get("/pipeline-stages", response_model=List[schemas.PipelineStageResponse])
def list_stages(
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stages = PipelineStageCRUD.get_all(db)
    if lang:
        from ...utils.translator import translate_text
        result = []
        for s in stages:
            row = schemas.PipelineStageResponse.model_validate(s)
            row.name = translate_text(db, row.name, lang)
            result.append(row)
        return result
    return stages


# ─── Opportunities ───────────────────────────────────────
def _enrich_opp(db: Session, opp, lang: str | None = None) -> schemas.OpportunityResponse:
    row = schemas.OpportunityResponse.model_validate(opp)
    row.email = opp.contact.email if opp.contact else None
    row.trips = [
        schemas.TripBriefResponse.model_validate(ot.trip)
        for ot in opp.opportunity_trips
        if ot.trip
    ]
    if lang:
        from ...utils.translator import translate_text
        row.title = translate_text(db, row.title, lang)
        if row.source:
            row.source = translate_text(db, row.source, lang)
        if row.stage:
            row.stage.name = translate_text(db, row.stage.name, lang)
        for t in row.trips:
            t.title = translate_text(db, t.title, lang)
            t.destination = translate_text(db, t.destination, lang)
    return row


@router.post("/opportunities", response_model=schemas.OpportunityResponse, status_code=201)
def create_opportunity(
    data: schemas.OpportunityCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    opp = OpportunityCRUD.create(db, data)
    return _enrich_opp(db, opp)


@router.get("/opportunities", response_model=List[schemas.OpportunityResponse])
def list_opportunities(
    skip: int = 0,
    limit: int = 100,
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    opps = OpportunityCRUD.get_all(db, skip=skip, limit=limit)
    return [_enrich_opp(db, o, lang) for o in opps]


@router.put("/opportunities/{opp_id}", response_model=schemas.OpportunityResponse)
def update_opportunity(
    opp_id: str,
    data: schemas.OpportunityUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    opp = OpportunityCRUD.get_by_id(db, opp_id)
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    opp = OpportunityCRUD.update(db, opp, data.model_dump(exclude_none=True))
    return _enrich_opp(db, opp)


@router.delete("/opportunities/{opp_id}", status_code=204)
def delete_opportunity(
    opp_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    opp = OpportunityCRUD.get_by_id(db, opp_id)
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    OpportunityCRUD.delete(db, opp)


# ─── Opportunity ↔ Trip links ─────────────────────────────
@router.get("/opportunities/{opp_id}/trips", response_model=List[schemas.TripBriefResponse])
def list_opp_trips(
    opp_id: str,
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    opp = OpportunityCRUD.get_by_id(db, opp_id)
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    trips = [schemas.TripBriefResponse.model_validate(ot.trip) for ot in opp.opportunity_trips if ot.trip]
    if lang:
        from ...utils.translator import translate_text
        for t in trips:
            t.title = translate_text(db, t.title, lang)
            t.destination = translate_text(db, t.destination, lang)
    return trips


@router.post("/opportunities/{opp_id}/trips/{trip_id}", status_code=201)
def add_trip_to_opp(
    opp_id: str,
    trip_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    opp = OpportunityCRUD.get_by_id(db, opp_id)
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    return OpportunityTripCRUD.add(db, opp_id, trip_id)


@router.delete("/opportunities/{opp_id}/trips/{trip_id}", status_code=204)
def remove_trip_from_opp(
    opp_id: str,
    trip_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    OpportunityTripCRUD.remove(db, opp_id, trip_id)


@router.get("/trips/{trip_id}/opportunities", response_model=List[schemas.OpportunityResponse])
def list_trip_opportunities(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    links = OpportunityTripCRUD.list_by_trip(db, trip_id)
    return [_enrich_opp(db, ot.opportunity) for ot in links if ot.opportunity]


# ─── Contact's booked trips ───────────────────────────────
@router.get("/contacts/{contact_id}/trips", response_model=List[schemas.TripBriefResponse])
def list_contact_trips(
    contact_id: str,
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    contact = ContactCRUD.get_by_id(db, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    user = db.query(models.User).filter(models.User.email == contact.email).first()
    if not user:
        return []
    bookings = db.query(models.Booking).filter(models.Booking.customer_id == user.id).all()
    seen, trips = set(), []
    for b in bookings:
        if b.tour and b.tour.trip and b.tour.trip.id not in seen:
            seen.add(b.tour.trip.id)
            row = schemas.TripBriefResponse.model_validate(b.tour.trip)
            if lang:
                from ...utils.translator import translate_text
                row.title = translate_text(db, row.title, lang)
                row.destination = translate_text(db, row.destination, lang)
            trips.append(row)
    return trips


# ─── Calendar (CRM's own tab — independent of Manage Dates / Tour rows) ──
@router.get("/calendar-events", response_model=List[schemas.CalendarEventResponse])
def list_calendar_events(
    skip: int = 0,
    limit: int = 500,
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    events = CRMCalendarEventCRUD.get_all(db, skip=skip, limit=limit)
    if lang:
        from ...utils.translator import translate_text
        result = []
        for e in events:
            row = schemas.CalendarEventResponse.model_validate(e)
            row.status = translate_text(db, row.status, lang)
            result.append(row)
        return result
    return events


@router.post("/calendar-events", response_model=schemas.CalendarEventResponse, status_code=201)
def create_calendar_event(
    data: schemas.CalendarEventCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    event = CRMCalendarEventCRUD.create(db, data.model_dump())
    # Calendar events are we_travel-only (not read live by trip/tours), so this
    # just broadcasts locally for other admin users watching the calendar tab.
    publish_local("calendar_event.created", {"id": event.id})
    return event


@router.delete("/calendar-events/{event_id}", status_code=204)
def delete_calendar_event(
    event_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    event = CRMCalendarEventCRUD.get_by_id(db, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Calendar event not found")
    deleted_id = event.id
    CRMCalendarEventCRUD.delete(db, event)
    publish_local("calendar_event.deleted", {"id": deleted_id})


def dispatch_inquiry_reply_email(to_email: str, subject: str, body: str):
    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = settings.SMTP_USER
        msg["To"] = to_email

        # Format body to HTML (preserving newlines as <br>)
        html_content = f"""<!DOCTYPE html>
<html>
<body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
  <div style="max-width: 600px; margin: 20px auto; padding: 20px; border: 1px solid #ddd; border-radius: 8px; background-color: #fff;">
    <div style="background-color: #0EA5B7; color: white; padding: 15px; text-align: center; border-radius: 6px 6px 0 0;">
      <h2 style="margin: 0; font-size: 1.4rem;">We Travel Support</h2>
    </div>
    <div style="padding: 24px; min-height: 150px; font-size: 1rem; color: #4B5563;">
      {body.replace(chr(10), '<br>')}
    </div>
    <div style="background-color: #f9f9f9; padding: 15px; text-align: center; font-size: 0.8rem; color: #777; border-top: 1px solid #eee; border-radius: 0 0 6px 6px;">
      This email was sent by We Travel Admin. If you have questions, please contact us.<br>
      © 2026 We Travel. All rights reserved. | <a href="mailto:{settings.SMTP_USER}">{settings.SMTP_USER}</a>
    </div>
  </div>
</body>
</html>
"""
        part = MIMEText(html_content, "html")
        msg.attach(part)

        server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15)
        if settings.SMTP_PORT == 587 or not settings.SMTP_SECURE:
            server.starttls()
        if settings.SMTP_USER and settings.SMTP_PASS:
            server.login(settings.SMTP_USER, settings.SMTP_PASS)
        
        server.sendmail(settings.SMTP_USER, to_email, msg.as_string())
        server.quit()
        print(f"[CRM Reply] Successfully sent reply email to {to_email}")
    except Exception as e:
        print(f"[CRM Reply Error] Failed to send reply email to {to_email}: {e}")


class InquiryReplyRequest(BaseModel):
    email: EmailStr
    subject: str
    body: str


@router.post("/inquiries/reply")
def send_inquiry_reply(
    data: InquiryReplyRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
):
    background_tasks.add_task(
        dispatch_inquiry_reply_email,
        data.email,
        data.subject,
        data.body
    )
    return {"status": "ok", "message": "Reply email queued successfully"}


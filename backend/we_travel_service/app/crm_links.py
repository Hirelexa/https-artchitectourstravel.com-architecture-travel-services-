"""CRM helpers shared by the CRM router, bookings and payments
(platform tests 25/11 §3.1 / §3.4).

* Activity log entries + ``last_activity_at`` for opportunities.
* Pipeline stages looked up by name ("New", "Booked"…), created when missing.
* Opportunity creation / trip links (idempotent).
* Booking → opportunity: every booking (website or admin) is attached to the
  contact's open opportunity for that trip, or a new one
  "<trip title> – <contact name>" (source "Website booking" / "Admin booking"),
  and that opportunity moves to the "Booked" stage once the booking is
  confirmed or a payment is received. Safe to call any number of times.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from . import models

logger = logging.getLogger(__name__)

STAFF_ROLES = ("admin", "manager", "staff")
BOOKED_STAGE = "Booked"
LOST_STAGE = "Lost"
DEFAULT_STAGES = [
    ("New", "#E0F2FE", "Created from enquiries or added on the board."),
    ("Itinerary Shared", "#FFEDD5", "An initial proposal has been shared with the contact."),
    (BOOKED_STAGE, "#DCFCE7", "Moved automatically when a booking is confirmed or paid."),
    (LOST_STAGE, "#FEE2E2", "Not interested at this point in time."),
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _role(user) -> str:
    role = getattr(user, "role", None)
    return (role.value if hasattr(role, "value") else str(role or "")).lower()


# ───────────────────────────────────────────── people

def user_name(user: Optional[models.User]) -> Optional[str]:
    if user is None:
        return None
    name = (user.full_name or "").strip() or " ".join(
        p for p in [(user.first_name or "").strip(), (user.last_name or "").strip()] if p
    )
    return name or user.email


def users_by_id(db: Session, ids: Iterable[Optional[str]]) -> dict:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    return {u.id: u for u in db.query(models.User).filter(models.User.id.in_(wanted)).all()}


def staff_users(db: Session) -> list:
    users = db.query(models.User).filter(models.User.is_active.is_(True)).all()
    out = [u for u in users if _role(u) in STAFF_ROLES]
    out.sort(key=lambda u: (user_name(u) or "").lower())
    return out


def validate_staff_user(db: Session, user_id: Optional[str]) -> Optional[models.User]:
    """Returns the staff user, None for "unassigned", raises ValueError otherwise."""
    if not user_id:
        return None
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if user is None or _role(user) not in STAFF_ROLES:
        raise ValueError("Choose a team member from the list")
    return user


def contact_name(contact: Optional[models.Contact]) -> str:
    if contact is None:
        return ""
    name = f"{contact.first_name or ''} {contact.last_name or ''}".strip()
    return name or (contact.email or "")


def find_contact_by_email(db: Session, email: Optional[str]) -> Optional[models.Contact]:
    email = (email or "").strip().lower()
    if not email:
        return None
    return (
        db.query(models.Contact)
        # lower(btrim(email)): the key of uq_we_travel_contacts_email_ci (02/12).
        .filter(func.lower(func.trim(models.Contact.email)) == email)
        .order_by(models.Contact.created_at.asc())
        .first()
    )


# ───────────────────────────────────────────── activity

def log_activity(
    db: Session,
    contact_id: Optional[str],
    type_: str,
    description: str,
    opportunity_id: Optional[str] = None,
    user_id: Optional[str] = None,
    commit: bool = True,
) -> Optional[models.ActivityLog]:
    """Activity entry on the contact (and opportunity) + opportunity.last_activity_at."""
    if not contact_id:
        return None
    entry = models.ActivityLog(
        contact_id=contact_id, type=type_, description=description,
        opportunity_id=opportunity_id, user_id=user_id,
    )
    db.add(entry)
    if opportunity_id:
        opp = db.query(models.Opportunity).filter(models.Opportunity.id == opportunity_id).first()
        if opp is not None:
            opp.last_activity_at = _now()
    if commit:
        db.commit()
    return entry


def touch_contact_opportunities(db: Session, contact_id: str, only: Optional[str] = None) -> None:
    """Something happened on the contact (note, task, email): bump the
    opportunity it was about, or all the contact's opportunities."""
    q = db.query(models.Opportunity).filter(models.Opportunity.contact_id == contact_id)
    if only:
        q = q.filter(models.Opportunity.id == only)
    for opp in q.all():
        opp.last_activity_at = _now()


# ───────────────────────────────────────────── stages

def ordered_stages(db: Session) -> list:
    return db.query(models.PipelineStage).order_by(models.PipelineStage.order_index, models.PipelineStage.name).all()


def stage_by_name(db: Session, name: str, create: bool = False, color: Optional[str] = None) -> Optional[models.PipelineStage]:
    stage = (
        db.query(models.PipelineStage)
        .filter(func.lower(models.PipelineStage.name) == name.strip().lower())
        .first()
    )
    if stage is None and create:
        last = db.query(func.max(models.PipelineStage.order_index)).scalar()
        defaults = {n.lower(): (c, d) for n, c, d in DEFAULT_STAGES}
        c, d = defaults.get(name.lower(), (color or "#E5E7EB", None))
        stage = models.PipelineStage(name=name, color_code=color or c, description=d, order_index=(last or 0) + 1)
        db.add(stage)
        db.flush()
    return stage


def first_stage(db: Session) -> models.PipelineStage:
    stages = ordered_stages(db)
    if stages:
        return stages[0]
    for i, (n, c, d) in enumerate(DEFAULT_STAGES):
        db.add(models.PipelineStage(name=n, color_code=c, description=d, order_index=i))
    db.flush()
    return ordered_stages(db)[0]


def _is_lost(opp: models.Opportunity) -> bool:
    return bool(opp.stage and (opp.stage.name or "").strip().lower() == LOST_STAGE.lower())


# ───────────────────────────────────────────── opportunities & trips

def create_opportunity(
    db: Session,
    *,
    contact: models.Contact,
    title: str,
    stage: Optional[models.PipelineStage] = None,
    source: Optional[str] = None,
    value: Optional[float] = None,
    assigned_to: Optional[str] = None,
    user_id: Optional[str] = None,
    trip: Optional[models.Trip] = None,
    note: Optional[str] = None,
    commit: bool = True,
) -> models.Opportunity:
    stage = stage or first_stage(db)
    opp = models.Opportunity(
        title=title.strip()[:250], contact_id=contact.id, stage_id=stage.id,
        source=(source or None), value=value, assigned_to=assigned_to or None,
        last_activity_at=_now(),
    )
    db.add(opp)
    db.flush()
    log_activity(
        db, contact.id, "opportunity_created",
        f"Opportunity “{opp.title}” created in stage “{stage.name}”" + (f" (source: {source})" if source else ""),
        opportunity_id=opp.id, user_id=user_id, commit=False,
    )
    if trip is not None:
        link_trip(db, opp, trip, user_id=user_id, commit=False)
    if note and note.strip():
        db.add(models.Note(contact_id=contact.id, opportunity_id=opp.id, body=note.strip(), created_by=user_id))
        log_activity(db, contact.id, "note_added", "Note added", opportunity_id=opp.id, user_id=user_id, commit=False)
    if commit:
        db.commit()
        db.refresh(opp)
    return opp


def link_trip(db: Session, opp: models.Opportunity, trip: models.Trip, user_id: Optional[str] = None, commit: bool = True):
    existing = (
        db.query(models.OpportunityTrip)
        .filter(models.OpportunityTrip.opportunity_id == opp.id, models.OpportunityTrip.trip_id == trip.id)
        .first()
    )
    if existing is not None:
        return existing
    link = models.OpportunityTrip(opportunity_id=opp.id, trip_id=trip.id)
    db.add(link)
    db.flush()
    log_activity(db, opp.contact_id, "trip_linked", f"Trip “{trip.title}” linked to “{opp.title}”",
                 opportunity_id=opp.id, user_id=user_id, commit=False)
    if commit:
        db.commit()
        db.refresh(link)
    return link


def unlink_trip(db: Session, opp: models.Opportunity, trip_id: str, user_id: Optional[str] = None) -> bool:
    link = (
        db.query(models.OpportunityTrip)
        .filter(models.OpportunityTrip.opportunity_id == opp.id, models.OpportunityTrip.trip_id == trip_id)
        .first()
    )
    if link is None:
        return False
    title = link.trip.title if link.trip else trip_id
    db.delete(link)
    log_activity(db, opp.contact_id, "trip_unlinked", f"Trip “{title}” removed from “{opp.title}”",
                 opportunity_id=opp.id, user_id=user_id, commit=False)
    db.commit()
    return True


def move_stage(db: Session, opp: models.Opportunity, stage: models.PipelineStage, user_id: Optional[str] = None,
               reason: Optional[str] = None, commit: bool = True) -> bool:
    if opp.stage_id == stage.id:
        return False
    old = opp.stage.name if opp.stage else "—"
    opp.stage_id = stage.id
    log_activity(db, opp.contact_id, "stage_changed",
                 f"Stage changed: {old} → {stage.name}" + (f" ({reason})" if reason else ""),
                 opportunity_id=opp.id, user_id=user_id, commit=False)
    if commit:
        db.commit()
    return True


# ───────────────────────────────────────────── bookings → opportunities

def _booking_paid(db: Session, booking: models.Booking) -> bool:
    status = getattr(booking.status, "value", booking.status)
    if status in ("confirmed", "completed"):
        return True
    if (booking.deposit_paid or 0) > 0:
        return True
    return (
        db.query(models.Payment)
        .filter(models.Payment.booking_id == booking.id, models.Payment.status == "completed")
        .count() > 0
    )


def _fill_profile(contact: models.Contact, booking: models.Booking) -> None:
    """Contact profile 23/12: the lead traveller's address / identity go on the
    contact when it has none yet. Never raises."""
    try:
        from .contact_profile import fill_from_participant
        lead = next((p for p in booking.participants or [] if p.is_lead), None) or next(iter(booking.participants or []), None)
        if lead is not None:
            fill_from_participant(contact, lead)
    except Exception:  # noqa: BLE001
        logger.exception("Contact profile fill failed for booking %s", getattr(booking, "id", "?"))


def _contact_for_booking(db: Session, booking: models.Booking, source: Optional[str]) -> Optional[models.Contact]:
    user = db.query(models.User).filter(models.User.id == booking.customer_id).first() if booking.customer_id else None
    email = (getattr(user, "email", None) or "").strip().lower()
    first = last = ""
    if not email:
        for p in booking.participants or []:
            if p.email:
                email, first, last = p.email.strip().lower(), p.first_name or "", p.last_name or ""
                break
    if not email:
        return None
    contact = find_contact_by_email(db, email)
    if contact is not None:
        _fill_profile(contact, booking)
        return contact
    if user is not None:
        full = (user.full_name or "").strip()
        first = user.first_name or (full.split(" ", 1)[0] if full else "")
        last = user.last_name or (full.split(" ", 1)[1] if " " in full else "")
    contact = models.Contact(first_name=first or email.split("@")[0], last_name=last or "", email=email,
                             source=source or "Booking", status=models.ContactStatus.LEAD)
    _fill_profile(contact, booking)
    db.add(contact)
    db.flush()
    log_activity(db, contact.id, "contact_created", f"Contact created from booking #{booking.id[:8].upper()}", commit=False)
    return contact


def sync_booking_opportunity(db: Session, booking_id: str, source: Optional[str] = None) -> Optional[models.Opportunity]:
    booking = db.query(models.Booking).filter(models.Booking.id == booking_id).first()
    if booking is None:
        return None
    tour = db.query(models.Tour).filter(models.Tour.id == booking.tour_id).first() if booking.tour_id else None
    trip = db.query(models.Trip).filter(models.Trip.id == tour.trip_id).first() if tour else None
    if trip is None:
        return None
    if getattr(booking.status, "value", booking.status) == "cancelled":
        return None
    contact = _contact_for_booking(db, booking, source)
    if contact is None:
        return None
    ref = f"#{booking.id[:8].upper()}"
    # The contact's opportunity for this trip: prefer one that isn't Lost.
    candidates = (
        db.query(models.Opportunity)
        .join(models.OpportunityTrip, models.OpportunityTrip.opportunity_id == models.Opportunity.id)
        .filter(models.Opportunity.contact_id == contact.id, models.OpportunityTrip.trip_id == trip.id)
        .order_by(models.Opportunity.created_at.desc())
        .all()
    )
    opp = next((o for o in candidates if not _is_lost(o)), None)
    if opp is None:
        title = f"{trip.title or 'Trip'} – {contact_name(contact)}"
        opp = create_opportunity(
            db, contact=contact, title=title, source=source or "Booking",
            value=booking.total_price, trip=trip, commit=False,
        )
        log_activity(db, contact.id, "booking_linked", f"Booking {ref} created for “{trip.title}”",
                     opportunity_id=opp.id, commit=False)
    elif not any(
        (log.description or "").startswith(f"Booking {ref}")
        for log in db.query(models.ActivityLog).filter(models.ActivityLog.opportunity_id == opp.id).all()
    ):
        log_activity(db, contact.id, "booking_linked", f"Booking {ref} created for “{trip.title}”",
                     opportunity_id=opp.id, commit=False)
        if opp.value is None and booking.total_price:
            opp.value = booking.total_price
    if _booking_paid(db, booking):
        booked = stage_by_name(db, BOOKED_STAGE, create=True)
        move_stage(db, opp, booked, reason=f"booking {ref} confirmed / paid", commit=False)
    db.commit()
    return opp


def safe_sync_booking(db: Session, booking_id: Optional[str], source: Optional[str] = None) -> None:
    """Hook used by bookings and payments. Never raises."""
    if not booking_id:
        return
    try:
        sync_booking_opportunity(db, booking_id, source=source)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("CRM booking → opportunity link failed for booking %s", booking_id)


# ───────────────────────────────────────────── enquiries → opportunities

def opportunity_from_enquiry(
    db: Session,
    *,
    email: str,
    first_name: Optional[str] = None,
    last_name: Optional[str] = None,
    phone: Optional[str] = None,
    title: Optional[str] = None,
    source: Optional[str] = None,
    message: Optional[str] = None,
    user_id: Optional[str] = None,
) -> models.Opportunity:
    """Contact (found by email or created) + an opportunity in the first stage.
    Re-running it for the same enquiry returns the existing opportunity."""
    contact = find_contact_by_email(db, email)
    if contact is None:
        contact = models.Contact(first_name=(first_name or email.split("@")[0]).strip(), last_name=(last_name or "").strip(),
                                 email=email.strip().lower(), phone=phone or None, source=source or "Website enquiry",
                                 status=models.ContactStatus.LEAD)
        db.add(contact)
        db.flush()
        log_activity(db, contact.id, "contact_created", "Contact created from a website enquiry", user_id=user_id, commit=False)
    title = (title or f"Enquiry – {contact_name(contact)}").strip()
    existing = (
        db.query(models.Opportunity)
        .filter(models.Opportunity.contact_id == contact.id, models.Opportunity.title == title)
        .first()
    )
    if existing is not None:
        return existing
    return create_opportunity(db, contact=contact, title=title, source=source or "Website enquiry",
                              user_id=user_id, note=message)


# ───────────────────────────────────────────── task reminders (opt-in)

def send_task_reminders(db: Session) -> dict:
    """Scheduled job, OFF unless CRM_TASK_REMINDER_EMAILS=1: one email per day to
    each assignee listing their CRM tasks that are due today or overdue."""
    import os

    if os.getenv("CRM_TASK_REMINDER_EMAILS", "0") != "1":
        return {"skipped": "CRM_TASK_REMINDER_EMAILS is not 1"}
    today = datetime.now(timezone.utc).date().isoformat()
    tasks = (
        db.query(models.CRMTask)
        .filter(models.CRMTask.assigned_to.isnot(None), models.CRMTask.due_date.isnot(None))
        .all()
    )
    due: dict = {}
    for t in tasks:
        if t.completed or t.reminder_sent_on == today:
            continue
        day = t.due_date.astimezone(timezone.utc).date().isoformat() if t.due_date.tzinfo else t.due_date.date().isoformat()
        if day <= today:
            due.setdefault(t.assigned_to, []).append((day, t))
    sent = 0
    if not due:
        return {"sent": 0}
    from .services import EmailService

    from .public_urls import admin_url

    admin = admin_url() or ""
    for user_id, items in due.items():
        user = db.query(models.User).filter(models.User.id == user_id).first()
        if user is None or not user.email:
            continue
        rows = "".join(
            f"<li>{'<b>Overdue</b> · ' if d < today else ''}{d[8:10]}/{d[5:7]}/{d[0:4]} — {t.title}"
            f" ({contact_name(t.contact)})</li>"
            for d, t in sorted(items, key=lambda x: x[0])
        )
        link = f'<p><a href="{admin}/crm/tasks">Open my tasks</a></p>' if admin else ""
        html = f"<p>Hello {user_name(user)},</p><p>These CRM tasks need your attention:</p><ul>{rows}</ul>{link}"
        if EmailService._send(user.email, f"CRM tasks due: {len(items)}", html):
            sent += 1
            for _d, t in items:
                t.reminder_sent_on = today
            db.commit()
    return {"sent": sent}

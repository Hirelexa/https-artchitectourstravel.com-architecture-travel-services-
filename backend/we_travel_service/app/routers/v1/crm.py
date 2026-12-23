"""CRM: contacts, pipeline stages, opportunities, notes, tasks, activity,
trip links and contact emails (platform tests 25/11 §3.1–3.4)."""
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ...config import settings
from ...db_config import get_db
from ... import schemas, models
from ... import crm_links
from ...contact_profile import clean_interests, relative_out
from ...crud import ContactCRUD, NoteCRUD, ActivityLogCRUD, CRMCalendarEventCRUD
from ...services import CRMService
from ...middleware.auth import get_current_user
from ...models import User
from ...realtime.bus import publish_local

router = APIRouter()


def _tr(db: Session, text: Optional[str], lang: Optional[str]) -> Optional[str]:
    if not text or not lang or lang[:2].lower() == "en":
        return text
    from ...utils.translator import translate_text
    return translate_text(db, text, lang)


def _status_str(value) -> Optional[str]:
    return getattr(value, "value", value)


# ─── Team members (owner / assignee pickers) ─────────────
@router.get("/crm/staff-users", response_model=List[schemas.StaffUserResponse])
def list_staff_users(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return [
        schemas.StaffUserResponse(id=u.id, email=u.email, name=crm_links.user_name(u) or u.email or u.id, role=_status_str(u.role))
        for u in crm_links.staff_users(db)
    ]


# ─── Contacts ────────────────────────────────────────────
def _contact_trip_ids(db: Session) -> dict:
    """{contact_id: {trip ids}} — trips on the contact's opportunities + booked trips."""
    out: dict = {}
    rows = (
        db.query(models.Opportunity.contact_id, models.OpportunityTrip.trip_id)
        .join(models.OpportunityTrip, models.OpportunityTrip.opportunity_id == models.Opportunity.id)
        .all()
    )
    for cid, tid in rows:
        out.setdefault(cid, set()).add(tid)
    booked = (
        db.query(func.lower(models.User.email), models.Tour.trip_id)
        .join(models.Booking, models.Booking.customer_id == models.User.id)
        .join(models.Tour, models.Tour.id == models.Booking.tour_id)
        .all()
    )
    by_email: dict = {}
    for email, tid in booked:
        if email and tid:
            by_email.setdefault(email, set()).add(tid)
    if by_email:
        for cid, email in db.query(models.Contact.id, func.lower(models.Contact.email)).all():
            if email in by_email:
                out.setdefault(cid, set()).update(by_email[email])
    return out


def _contact_out(db: Session, c: models.Contact, lang: Optional[str], trip_map: Optional[dict] = None) -> schemas.ContactResponse:
    stats = ContactCRUD._booking_stats(db, c) if c.email else {"trips_count": 0, "total_booked": 0.0, "last_booked_at": None}
    row = schemas.ContactResponse.model_validate(c)
    row.trips_count = stats["trips_count"]
    row.total_booked = stats["total_booked"] or 0.0
    row.last_booked_at = stats["last_booked_at"]
    row.trip_ids = sorted((trip_map or {}).get(c.id, set()))
    if lang:
        row.status = _tr(db, _status_str(row.status), lang)
        row.source = _tr(db, row.source, lang)
    return row


@router.post("/contacts", response_model=schemas.ContactResponse, status_code=201)
def create_contact(
    data: schemas.ContactCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if crm_links.find_contact_by_email(db, data.email):
        raise HTTPException(status_code=409, detail=f"A contact with the email {data.email} already exists")
    contact = CRMService.create_contact(db, data)
    publish_local("contact.created", {"id": contact.id, "email": contact.email})
    return _contact_out(db, contact, None)


@router.get("/contacts", response_model=List[schemas.ContactResponse])
def list_contacts(
    skip: int = 0,
    limit: int = 1000,
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    contacts = (
        db.query(models.Contact).order_by(models.Contact.created_at.desc()).offset(skip).limit(min(limit, 5000)).all()
    )
    trip_map = _contact_trip_ids(db)
    return [_contact_out(db, c, lang, trip_map) for c in contacts]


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
    return _contact_out(db, contact, lang, _contact_trip_ids(db))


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
    # exclude_unset: the profile fields can be cleared by sending null; the
    # identity / status columns keep their value when null is sent.
    changes = data.model_dump(exclude_unset=True)
    for required in ("first_name", "last_name", "email", "status"):
        if changes.get(required) is None:
            changes.pop(required, None)
    if "interests" in changes:
        changes["interests"] = clean_interests(changes["interests"])
    for key, value in list(changes.items()):
        if isinstance(value, str) and key not in ("description", "address"):
            changes[key] = value.strip() or None
    if changes.get("email"):
        other = crm_links.find_contact_by_email(db, changes["email"])
        if other is not None and other.id != contact.id:
            raise HTTPException(status_code=409, detail=f"Another contact already uses {changes['email']}")
    contact = ContactCRUD.update(db, contact, changes)
    return _contact_out(db, contact, None)


# ─── Contact profile 23/12: relatives and past trips ──────
def _profile_contact(db: Session, contact_id: str) -> models.Contact:
    contact = ContactCRUD.get_by_id(db, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    return contact


@router.get("/contacts/{contact_id}/relatives", response_model=List[schemas.ContactRelativeOut])
def list_relatives(contact_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    _profile_contact(db, contact_id)
    rows = db.query(models.ContactRelative).filter(models.ContactRelative.contact_id == contact_id) \
        .order_by(models.ContactRelative.created_at).all()
    return [relative_out(r) for r in rows]


def _apply_relative(row: models.ContactRelative, data: schemas.ContactRelativeIn) -> None:
    if not ((data.first_name or "").strip() or (data.last_name or "").strip()):
        raise HTTPException(status_code=400, detail="A relative needs a first or last name")
    for field in ("first_name", "last_name", "email", "phone", "notes"):
        value = getattr(data, field)
        setattr(row, field, (value or "").strip() or None)
    row.relationship_type = (data.relationship or "").strip() or None
    row.date_of_birth = data.date_of_birth
    row.is_emergency_contact = bool(data.is_emergency_contact)


@router.post("/contacts/{contact_id}/relatives", response_model=schemas.ContactRelativeOut, status_code=201)
def add_relative(contact_id: str, data: schemas.ContactRelativeIn, db: Session = Depends(get_db),
                 current_user: User = Depends(get_current_user)):
    _profile_contact(db, contact_id)
    row = models.ContactRelative(contact_id=contact_id)
    _apply_relative(row, data)
    db.add(row)
    db.commit()
    db.refresh(row)
    return relative_out(row)


@router.put("/contacts/{contact_id}/relatives/{relative_id}", response_model=schemas.ContactRelativeOut)
def update_relative(contact_id: str, relative_id: str, data: schemas.ContactRelativeIn,
                    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    row = db.query(models.ContactRelative).filter(
        models.ContactRelative.id == relative_id, models.ContactRelative.contact_id == contact_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Relative not found")
    _apply_relative(row, data)
    db.commit()
    db.refresh(row)
    return relative_out(row)


@router.delete("/contacts/{contact_id}/relatives/{relative_id}", status_code=204)
def delete_relative(contact_id: str, relative_id: str, db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user)):
    row = db.query(models.ContactRelative).filter(
        models.ContactRelative.id == relative_id, models.ContactRelative.contact_id == contact_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Relative not found")
    db.delete(row)
    db.commit()


@router.get("/contacts/{contact_id}/past-trips", response_model=List[schemas.ContactPastTripOut])
def list_past_trips(contact_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Trips registered by staff (editable) + trips booked on this platform
    (read-only, ``source="booking"``), newest first."""
    contact = _profile_contact(db, contact_id)
    out: list = []
    for r in db.query(models.ContactPastTrip).filter(models.ContactPastTrip.contact_id == contact_id).all():
        out.append(schemas.ContactPastTripOut(
            id=r.id, contact_id=contact_id, trip_name=r.trip_name, destination=r.destination,
            trip_date=r.trip_date, year=r.year or (r.trip_date.year if r.trip_date else None),
            notes=r.notes, source="manual"))
    if contact.email:
        user = db.query(models.User).filter(func.lower(models.User.email) == contact.email.strip().lower()).first()
        bookings = db.query(models.Booking).filter(models.Booking.customer_id == user.id).all() if user else []
        for b in bookings:
            if (_status_str(b.status) or "") == "cancelled":
                continue
            trip = b.tour.trip if b.tour else None
            when = None
            raw = getattr(b, "departure_date", None) or (b.tour.departure_date if b.tour else None)
            if raw is not None:
                when = raw.date() if hasattr(raw, "date") else raw
            out.append(schemas.ContactPastTripOut(
                id=f"booking:{b.id}", contact_id=contact_id,
                trip_name=(trip.title if trip else None) or "Trip", destination=getattr(trip, "destination", None),
                trip_date=when, year=when.year if when else None, notes=None, source="booking"))
    out.sort(key=lambda r: (r.trip_date or date(r.year or 1, 1, 1)).toordinal(), reverse=True)
    return out


@router.post("/contacts/{contact_id}/past-trips", response_model=schemas.ContactPastTripOut, status_code=201)
def add_past_trip(contact_id: str, data: schemas.ContactPastTripIn, db: Session = Depends(get_db),
                  current_user: User = Depends(get_current_user)):
    _profile_contact(db, contact_id)
    name = (data.trip_name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="The trip name is required")
    row = models.ContactPastTrip(
        contact_id=contact_id, trip_name=name[:255], destination=(data.destination or "").strip() or None,
        trip_date=data.trip_date, year=data.year or (data.trip_date.year if data.trip_date else None),
        notes=(data.notes or "").strip() or None)
    db.add(row)
    db.commit()
    db.refresh(row)
    return schemas.ContactPastTripOut(
        id=row.id, contact_id=contact_id, trip_name=row.trip_name, destination=row.destination,
        trip_date=row.trip_date, year=row.year, notes=row.notes, source="manual")


@router.delete("/contacts/{contact_id}/past-trips/{past_trip_id}", status_code=204)
def delete_past_trip(contact_id: str, past_trip_id: str, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user)):
    row = db.query(models.ContactPastTrip).filter(
        models.ContactPastTrip.id == past_trip_id, models.ContactPastTrip.contact_id == contact_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Past trip not found (trips booked on the platform are read-only)")
    db.delete(row)
    db.commit()


@router.delete("/contacts/{contact_id}", status_code=204)
def delete_contact(
    contact_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    contact = ContactCRUD.get_by_id(db, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    db.query(models.CRMEmailMessage).filter(models.CRMEmailMessage.contact_id == contact_id).delete(synchronize_session=False)
    ContactCRUD.delete(db, contact)


# ─── Lead Convert ────────────────────────────────────────
@router.post("/contacts/{contact_id}/convert", response_model=schemas.ContactResponse)
def convert_lead(
    contact_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return _contact_out(db, CRMService.convert_lead(db, contact_id), None)


# ─── Notes ───────────────────────────────────────────────
def _note_out(note: models.Note, users: dict) -> schemas.NoteResponse:
    row = schemas.NoteResponse.model_validate(note)
    row.author_name = crm_links.user_name(users.get(note.created_by)) if note.created_by else None
    return row


@router.post("/contacts/{contact_id}/notes", response_model=schemas.NoteResponse, status_code=201)
def add_note(
    contact_id: str,
    data: schemas.NoteCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    note = CRMService.add_note(db, contact_id, data.body, current_user.id, opportunity_id=data.opportunity_id)
    return _note_out(note, {current_user.id: current_user})


@router.get("/contacts/{contact_id}/notes", response_model=List[schemas.NoteResponse])
def list_notes(
    contact_id: str,
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    notes = sorted(NoteCRUD.get_by_contact(db, contact_id), key=lambda n: n.created_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    users = crm_links.users_by_id(db, [n.created_by for n in notes])
    result = []
    for n in notes:
        row = _note_out(n, users)
        row.body = _tr(db, row.body, lang)
        result.append(row)
    return result


# ─── CRM Tasks ───────────────────────────────────────────
def _due_value(dt: Optional[datetime]) -> Optional[datetime]:
    """Due dates are calendar days: keep the day that was picked (in the
    offset it was sent with) and store it as UTC midnight."""
    if dt is None:
        return None
    d = dt.date()
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _due_on(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    return dt.date().isoformat()


def _today(value: Optional[str]) -> str:
    if value:
        try:
            return date.fromisoformat(value[:10]).isoformat()
        except ValueError:
            pass
    return datetime.now(timezone.utc).date().isoformat()


def _tasks_out(db: Session, tasks: list) -> List[schemas.CRMTaskResponse]:
    users = crm_links.users_by_id(db, [t.assigned_to for t in tasks])
    contact_ids = {t.contact_id for t in tasks if t.contact_id}
    contacts = {c.id: c for c in db.query(models.Contact).filter(models.Contact.id.in_(contact_ids)).all()} if contact_ids else {}
    opp_ids = {t.opportunity_id for t in tasks if t.opportunity_id}
    opps = {o.id: o for o in db.query(models.Opportunity).filter(models.Opportunity.id.in_(opp_ids)).all()} if opp_ids else {}
    out = []
    for t in tasks:
        row = schemas.CRMTaskResponse.model_validate(t)
        row.completed = bool(t.completed)
        row.due_on = _due_on(t.due_date)
        row.assigned_to_name = crm_links.user_name(users.get(t.assigned_to)) if t.assigned_to else None
        c = contacts.get(t.contact_id)
        row.contact_name = crm_links.contact_name(c) if c else None
        row.contact_email = c.email if c else None
        o = opps.get(t.opportunity_id)
        row.opportunity_title = o.title if o else None
        out.append(row)
    return out


def _task_sort_key(t: models.CRMTask):
    due = _due_on(t.due_date) or "9999-12-31"
    return (1 if t.completed else 0, due if not t.completed else "", t.title or "")


@router.post("/contacts/{contact_id}/tasks", response_model=schemas.CRMTaskResponse, status_code=201)
def add_task(
    contact_id: str,
    data: schemas.CRMTaskCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if data.opportunity_id:
        opp = db.query(models.Opportunity).filter(models.Opportunity.id == data.opportunity_id).first()
        if opp is None or opp.contact_id != contact_id:
            raise HTTPException(status_code=422, detail="The opportunity does not belong to this contact")
    data = data.model_copy(update={"due_date": _due_value(data.due_date)})
    task = CRMService.add_task(db, contact_id, data, created_by=current_user.id)
    return _tasks_out(db, [task])[0]


@router.get("/contacts/{contact_id}/tasks", response_model=List[schemas.CRMTaskResponse])
def list_tasks(
    contact_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tasks = db.query(models.CRMTask).filter(models.CRMTask.contact_id == contact_id).all()
    return _tasks_out(db, sorted(tasks, key=_task_sort_key))


@router.get("/crm/tasks", response_model=List[schemas.CRMTaskResponse])
def list_all_tasks(
    status: str = "open",                     # open | done | overdue | due_today | all
    assigned_to: Optional[str] = None,        # user id | "me" | "unassigned"
    due_from: Optional[str] = None,
    due_to: Optional[str] = None,
    contact_id: Optional[str] = None,
    opportunity_id: Optional[str] = None,
    q: Optional[str] = None,
    today: Optional[str] = None,              # the viewer's local date (YYYY-MM-DD)
    limit: int = 1000,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(models.CRMTask)
    if assigned_to == "me":
        query = query.filter(models.CRMTask.assigned_to == current_user.id)
    elif assigned_to == "unassigned":
        query = query.filter(models.CRMTask.assigned_to.is_(None))
    elif assigned_to:
        query = query.filter(models.CRMTask.assigned_to == assigned_to)
    if contact_id:
        query = query.filter(models.CRMTask.contact_id == contact_id)
    if opportunity_id:
        query = query.filter(models.CRMTask.opportunity_id == opportunity_id)
    if status in ("open", "overdue", "due_today"):
        query = query.filter(or_(models.CRMTask.completed.is_(False), models.CRMTask.completed.is_(None)))
    elif status == "done":
        query = query.filter(models.CRMTask.completed.is_(True))
    tasks = query.all()
    day = _today(today)
    out = []
    for t in tasks:
        due = _due_on(t.due_date)
        if status == "overdue" and not (due and due < day):
            continue
        if status == "due_today" and due != day:
            continue
        if due_from and (not due or due < due_from[:10]):
            continue
        if due_to and (not due or due > due_to[:10]):
            continue
        out.append(t)
    rows = _tasks_out(db, sorted(out, key=_task_sort_key)[: max(1, min(limit, 5000))])
    if q:
        needle = q.strip().lower()
        rows = [r for r in rows if needle in " ".join(filter(None, [r.title, r.contact_name, r.contact_email, r.opportunity_title])).lower()]
    return rows


@router.get("/crm/tasks/summary")
def tasks_summary(
    today: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """In-app reminder counters ("due today" / "overdue"), for everyone and for me."""
    day = _today(today)
    tasks = db.query(models.CRMTask).filter(or_(models.CRMTask.completed.is_(False), models.CRMTask.completed.is_(None))).all()
    out = {"open": 0, "overdue": 0, "due_today": 0, "mine_open": 0, "mine_overdue": 0, "mine_due_today": 0, "today": day}
    for t in tasks:
        due = _due_on(t.due_date)
        mine = t.assigned_to == current_user.id
        out["open"] += 1
        out["mine_open"] += int(mine)
        if due and due < day:
            out["overdue"] += 1
            out["mine_overdue"] += int(mine)
        elif due == day:
            out["due_today"] += 1
            out["mine_due_today"] += int(mine)
    return out


def _get_task(db: Session, task_id: str, contact_id: Optional[str] = None) -> models.CRMTask:
    task = db.query(models.CRMTask).filter(models.CRMTask.id == task_id).first()
    if task is None or (contact_id and task.contact_id != contact_id):
        raise HTTPException(status_code=404, detail="Task not found")
    return task


def _update_task(db: Session, task: models.CRMTask, data: schemas.CRMTaskUpdate, user: User) -> schemas.CRMTaskResponse:
    changes = data.model_dump(exclude_unset=True)
    events = []
    if "title" in changes:
        title = (changes["title"] or "").strip()
        if not title:
            raise HTTPException(status_code=400, detail="Enter a task title")
        if title != task.title:
            task.title = title
            events.append("renamed")
    if "due_date" in changes:
        new_due = _due_value(changes["due_date"])
        if _due_on(new_due) != _due_on(task.due_date):
            task.due_date = new_due
            task.reminder_sent_on = None
            events.append(f"due {_due_on(new_due) or 'date removed'}")
    if "assigned_to" in changes:
        try:
            assignee = crm_links.validate_staff_user(db, changes["assigned_to"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        new_id = assignee.id if assignee else None
        if new_id != task.assigned_to:
            task.assigned_to = new_id
            events.append(f"assigned to {crm_links.user_name(assignee)}" if assignee else "unassigned")
    if "opportunity_id" in changes:
        oid = changes["opportunity_id"] or None
        if oid:
            opp = db.query(models.Opportunity).filter(models.Opportunity.id == oid).first()
            if opp is None or opp.contact_id != task.contact_id:
                raise HTTPException(status_code=422, detail="The opportunity does not belong to this contact")
        task.opportunity_id = oid
    if "completed" in changes and changes["completed"] is not None and bool(changes["completed"]) != bool(task.completed):
        task.completed = bool(changes["completed"])
        task.completed_at = datetime.now(timezone.utc) if task.completed else None
        events.append("completed" if task.completed else "reopened")
    if events:
        crm_links.log_activity(db, task.contact_id, "task_updated", f"Task “{task.title}”: " + ", ".join(events),
                               opportunity_id=task.opportunity_id, user_id=user.id, commit=False)
    db.commit()
    db.refresh(task)
    return _tasks_out(db, [task])[0]


@router.patch("/crm/tasks/{task_id}", response_model=schemas.CRMTaskResponse)
@router.put("/crm/tasks/{task_id}", response_model=schemas.CRMTaskResponse)
def update_task(task_id: str, data: schemas.CRMTaskUpdate, db: Session = Depends(get_db),
                current_user: User = Depends(get_current_user)):
    return _update_task(db, _get_task(db, task_id), data, current_user)


@router.patch("/contacts/{contact_id}/tasks/{task_id}", response_model=schemas.CRMTaskResponse)
@router.put("/contacts/{contact_id}/tasks/{task_id}", response_model=schemas.CRMTaskResponse)
def update_contact_task(contact_id: str, task_id: str, data: schemas.CRMTaskUpdate, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    return _update_task(db, _get_task(db, task_id, contact_id), data, current_user)


def _delete_task(db: Session, task: models.CRMTask, user: User) -> None:
    crm_links.log_activity(db, task.contact_id, "task_deleted", f"Task deleted: {task.title}",
                           opportunity_id=task.opportunity_id, user_id=user.id, commit=False)
    db.delete(task)
    db.commit()


@router.delete("/crm/tasks/{task_id}", status_code=204)
def delete_task(task_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    _delete_task(db, _get_task(db, task_id), current_user)


@router.delete("/contacts/{contact_id}/tasks/{task_id}", status_code=204)
def delete_contact_task(contact_id: str, task_id: str, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    _delete_task(db, _get_task(db, task_id, contact_id), current_user)


# ─── Timeline ────────────────────────────────────────────
@router.get("/contacts/{contact_id}/timeline", response_model=List[schemas.ActivityLogResponse])
def get_timeline(
    contact_id: str,
    opportunity_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    logs = ActivityLogCRUD.get_by_contact(db, contact_id)
    if opportunity_id:
        logs = [l for l in logs if not l.opportunity_id or l.opportunity_id == opportunity_id]
    users = crm_links.users_by_id(db, [l.user_id for l in logs])
    out = []
    for l in logs:
        row = schemas.ActivityLogResponse.model_validate(l)
        row.user_name = crm_links.user_name(users.get(l.user_id)) if l.user_id else None
        out.append(row)
    return out


# ─── Pipeline Stages ─────────────────────────────────────
def _stage_counts(db: Session) -> dict:
    return dict(db.query(models.Opportunity.stage_id, func.count(models.Opportunity.id)).group_by(models.Opportunity.stage_id).all())


def _stage_out(stage: models.PipelineStage, counts: dict, db: Session = None, lang: Optional[str] = None) -> schemas.PipelineStageResponse:
    row = schemas.PipelineStageResponse.model_validate(stage)
    row.opportunity_count = int(counts.get(stage.id, 0))
    if lang and db is not None:
        row.name = _tr(db, row.name, lang)
    return row


def _clean_stage_name(name: Optional[str]) -> str:
    name = (name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Enter a stage name")
    if len(name) > 40:
        raise HTTPException(status_code=400, detail="Stage names can have up to 40 characters")
    return name


def _check_unique_stage(db: Session, name: str, exclude_id: Optional[str] = None) -> None:
    other = crm_links.stage_by_name(db, name)
    if other is not None and other.id != exclude_id:
        raise HTTPException(status_code=409, detail=f"A stage called “{other.name}” already exists")


@router.post("/pipeline-stages", response_model=schemas.PipelineStageResponse, status_code=201)
def create_stage(
    data: schemas.PipelineStageCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    name = _clean_stage_name(data.name)
    _check_unique_stage(db, name)
    order = data.order_index
    if order is None:
        last = db.query(func.max(models.PipelineStage.order_index)).scalar()
        order = (last + 1) if last is not None else 0
    stage = models.PipelineStage(name=name, description=(data.description or "").strip()[:200] or None,
                                 color_code=data.color_code or "#E0F2FE", order_index=order)
    db.add(stage)
    db.commit()
    db.refresh(stage)
    return _stage_out(stage, {})


@router.get("/pipeline-stages", response_model=List[schemas.PipelineStageResponse])
def list_stages(
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    counts = _stage_counts(db)
    return [_stage_out(s, counts, db, lang) for s in crm_links.ordered_stages(db)]


@router.post("/pipeline-stages/reorder", response_model=List[schemas.PipelineStageResponse])
def reorder_stages(
    data: schemas.PipelineStageReorder,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stages = crm_links.ordered_stages(db)
    by_id = {s.id: s for s in stages}
    ordered = [by_id[i] for i in data.ids if i in by_id]
    ordered += [s for s in stages if s.id not in set(data.ids)]
    for idx, s in enumerate(ordered):
        s.order_index = idx
    db.commit()
    counts = _stage_counts(db)
    return [_stage_out(s, counts) for s in crm_links.ordered_stages(db)]


@router.put("/pipeline-stages/{stage_id}", response_model=schemas.PipelineStageResponse)
@router.patch("/pipeline-stages/{stage_id}", response_model=schemas.PipelineStageResponse)
def update_stage(
    stage_id: str,
    data: schemas.PipelineStageUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stage = db.query(models.PipelineStage).filter(models.PipelineStage.id == stage_id).first()
    if stage is None:
        raise HTTPException(status_code=404, detail="Stage not found")
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes:
        name = _clean_stage_name(changes["name"])
        _check_unique_stage(db, name, exclude_id=stage.id)
        stage.name = name
    if "description" in changes:
        stage.description = (changes["description"] or "").strip()[:200] or None
    if changes.get("color_code"):
        stage.color_code = changes["color_code"]
    if changes.get("order_index") is not None:
        stage.order_index = changes["order_index"]
    db.commit()
    db.refresh(stage)
    return _stage_out(stage, _stage_counts(db))


@router.delete("/pipeline-stages/{stage_id}", status_code=204)
def delete_stage(
    stage_id: str,
    move_to: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Deleting a stage that still has opportunities needs ``move_to`` (the stage they move to)."""
    stage = db.query(models.PipelineStage).filter(models.PipelineStage.id == stage_id).first()
    if stage is None:
        raise HTTPException(status_code=404, detail="Stage not found")
    if db.query(models.PipelineStage).count() <= 1:
        raise HTTPException(status_code=400, detail="The pipeline needs at least one stage")
    opps = db.query(models.Opportunity).filter(models.Opportunity.stage_id == stage_id).all()
    if opps:
        target = db.query(models.PipelineStage).filter(models.PipelineStage.id == move_to).first() if move_to else None
        if target is None or target.id == stage_id:
            n = len(opps)
            raise HTTPException(
                status_code=409,
                detail=f"“{stage.name}” still has {n} opportunit{'y' if n == 1 else 'ies'}. Choose the stage to move {'it' if n == 1 else 'them'} to before deleting it.",
            )
        for opp in opps:
            crm_links.move_stage(db, opp, target, user_id=current_user.id, reason=f"stage “{stage.name}” deleted", commit=False)
    db.flush()
    db.delete(stage)
    db.commit()
    remaining = crm_links.ordered_stages(db)
    for idx, s in enumerate(remaining):
        s.order_index = idx
    db.commit()


# ─── Opportunities ───────────────────────────────────────
def _enrich_opp(db: Session, opp, lang: str | None = None, users: Optional[dict] = None) -> schemas.OpportunityResponse:
    row = schemas.OpportunityResponse.model_validate(opp)
    row.email = opp.contact.email if opp.contact else None
    row.contact_name = crm_links.contact_name(opp.contact) if opp.contact else None
    if opp.assigned_to:
        user = (users or {}).get(opp.assigned_to)
        if user is None and users is None:
            user = db.query(models.User).filter(models.User.id == opp.assigned_to).first()
        row.assigned_to_name = crm_links.user_name(user)
    row.trips = [
        schemas.TripBriefResponse.model_validate(ot.trip)
        for ot in opp.opportunity_trips
        if ot.trip
    ]
    if lang:
        row.title = _tr(db, row.title, lang)
        row.source = _tr(db, row.source, lang)
        if row.stage:
            row.stage.name = _tr(db, row.stage.name, lang)
        for t in row.trips:
            t.title = _tr(db, t.title, lang)
            t.destination = _tr(db, t.destination, lang)
    return row


def _get_opp(db: Session, opp_id: str) -> models.Opportunity:
    opp = db.query(models.Opportunity).filter(models.Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    return opp


@router.post("/opportunities", response_model=schemas.OpportunityResponse, status_code=201)
def create_opportunity(
    data: schemas.OpportunityCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    contact = ContactCRUD.get_by_id(db, data.contact_id) if data.contact_id else None
    if contact is None:
        raise HTTPException(status_code=422, detail="Choose the contact this opportunity belongs to")
    title = (data.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="Enter an opportunity title")
    stage = None
    if data.stage_id:
        stage = db.query(models.PipelineStage).filter(models.PipelineStage.id == data.stage_id).first()
        if stage is None:
            raise HTTPException(status_code=422, detail="Unknown pipeline stage")
    try:
        crm_links.validate_staff_user(db, data.assigned_to)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    trip = None
    if data.trip_id:
        trip = db.query(models.Trip).filter(models.Trip.id == data.trip_id).first()
        if trip is None:
            raise HTTPException(status_code=404, detail="Trip not found")
    opp = crm_links.create_opportunity(
        db, contact=contact, title=title, stage=stage, source=(data.source or "").strip() or None,
        value=data.value, assigned_to=data.assigned_to, user_id=current_user.id, trip=trip, note=data.note,
    )
    return _enrich_opp(db, opp)


@router.post("/opportunities/from-inquiry", response_model=schemas.OpportunityResponse, status_code=201)
def opportunity_from_inquiry(
    data: schemas.OpportunityFromInquiry,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    first, last = data.first_name, data.last_name
    if not first and data.name:
        parts = data.name.strip().split(None, 1)
        first = parts[0] if parts else None
        last = parts[1] if len(parts) > 1 else ""
    opp = crm_links.opportunity_from_enquiry(
        db, email=str(data.email), first_name=first, last_name=last, phone=data.phone,
        title=data.title, source=data.source or "Website enquiry", message=data.message, user_id=current_user.id,
    )
    return _enrich_opp(db, opp)


@router.get("/opportunities", response_model=List[schemas.OpportunityResponse])
def list_opportunities(
    skip: int = 0,
    limit: int = 1000,
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    opps = (
        db.query(models.Opportunity).order_by(models.Opportunity.created_at.desc())
        .offset(skip).limit(min(limit, 5000)).all()
    )
    users = crm_links.users_by_id(db, [o.assigned_to for o in opps])
    return [_enrich_opp(db, o, lang, users) for o in opps]


@router.get("/opportunities/{opp_id}", response_model=schemas.OpportunityResponse)
def get_opportunity(opp_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return _enrich_opp(db, _get_opp(db, opp_id))


@router.put("/opportunities/{opp_id}", response_model=schemas.OpportunityResponse)
@router.patch("/opportunities/{opp_id}", response_model=schemas.OpportunityResponse)
def update_opportunity(
    opp_id: str,
    data: schemas.OpportunityUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    opp = _get_opp(db, opp_id)
    changes = data.model_dump(exclude_unset=True)
    details = []
    if "stage_id" in changes and changes["stage_id"] and changes["stage_id"] != opp.stage_id:
        stage = db.query(models.PipelineStage).filter(models.PipelineStage.id == changes["stage_id"]).first()
        if stage is None:
            raise HTTPException(status_code=422, detail="Unknown pipeline stage")
        crm_links.move_stage(db, opp, stage, user_id=current_user.id, commit=False)
    if "assigned_to" in changes and (changes["assigned_to"] or None) != opp.assigned_to:
        try:
            owner = crm_links.validate_staff_user(db, changes["assigned_to"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        opp.assigned_to = owner.id if owner else None
        crm_links.log_activity(db, opp.contact_id, "owner_changed",
                               f"Owner: {crm_links.user_name(owner) if owner else 'unassigned'}",
                               opportunity_id=opp.id, user_id=current_user.id, commit=False)
    if "title" in changes and changes["title"] is not None:
        title = changes["title"].strip()
        if not title:
            raise HTTPException(status_code=400, detail="Enter an opportunity title")
        if title != opp.title:
            opp.title = title
            details.append("title")
    if "source" in changes and (changes["source"] or None) != opp.source:
        opp.source = (changes["source"] or "").strip() or None
        details.append("source")
    if "value" in changes and changes["value"] != opp.value:
        opp.value = changes["value"]
        details.append("value")
    if details:
        crm_links.log_activity(db, opp.contact_id, "opportunity_updated", "Updated " + ", ".join(details),
                               opportunity_id=opp.id, user_id=current_user.id, commit=False)
    db.commit()
    db.refresh(opp)
    return _enrich_opp(db, opp)


@router.delete("/opportunities/{opp_id}", status_code=204)
def delete_opportunity(
    opp_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from ...crud import OpportunityCRUD

    opp = _get_opp(db, opp_id)
    crm_links.log_activity(db, opp.contact_id, "opportunity_deleted", f"Opportunity “{opp.title}” deleted",
                           user_id=current_user.id, commit=False)
    OpportunityCRUD.delete(db, opp)


# ─── Opportunity ↔ Trip links ─────────────────────────────
@router.get("/opportunities/{opp_id}/trips", response_model=List[schemas.TripBriefResponse])
def list_opp_trips(
    opp_id: str,
    lang: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    opp = _get_opp(db, opp_id)
    trips = [schemas.TripBriefResponse.model_validate(ot.trip) for ot in opp.opportunity_trips if ot.trip]
    for t in trips:
        t.title = _tr(db, t.title, lang)
        t.destination = _tr(db, t.destination, lang)
    return trips


@router.post("/opportunities/{opp_id}/trips/{trip_id}", status_code=201)
def add_trip_to_opp(
    opp_id: str,
    trip_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    opp = _get_opp(db, opp_id)
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    link = crm_links.link_trip(db, opp, trip, user_id=current_user.id)
    return {"id": link.id, "opportunity_id": opp.id, "trip_id": trip.id}


@router.delete("/opportunities/{opp_id}/trips/{trip_id}", status_code=204)
def remove_trip_from_opp(
    opp_id: str,
    trip_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    opp = _get_opp(db, opp_id)
    if not crm_links.unlink_trip(db, opp, trip_id, user_id=current_user.id):
        raise HTTPException(status_code=404, detail="This trip is not linked to the opportunity")


@router.get("/trips/{trip_id}/opportunities", response_model=List[schemas.OpportunityResponse])
def list_trip_opportunities(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    links = (
        db.query(models.OpportunityTrip).filter(models.OpportunityTrip.trip_id == trip_id)
        .order_by(models.OpportunityTrip.created_at.desc()).all()
    )
    opps = [ot.opportunity for ot in links if ot.opportunity]
    users = crm_links.users_by_id(db, [o.assigned_to for o in opps])
    return [_enrich_opp(db, o, users=users) for o in opps]


# ─── Contact ↔ trips (booked + via opportunities) ─────────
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
    rows: list = []
    seen = set()
    if contact.email:
        user = db.query(models.User).filter(func.lower(models.User.email) == contact.email.strip().lower()).first()
        bookings = db.query(models.Booking).filter(models.Booking.customer_id == user.id).order_by(models.Booking.created_at.desc()).all() if user else []
        for b in bookings:
            trip = b.tour.trip if b.tour else None
            if trip is None or ("booked", trip.id) in seen:
                continue
            seen.add(("booked", trip.id))
            row = schemas.TripBriefResponse.model_validate(trip)
            row.relation = "booked"
            row.booking_id = b.id
            row.booking_status = _status_str(b.status)
            rows.append(row)
    for opp in db.query(models.Opportunity).filter(models.Opportunity.contact_id == contact_id).all():
        for ot in opp.opportunity_trips:
            if ot.trip is None or ("opp", opp.id, ot.trip.id) in seen:
                continue
            seen.add(("opp", opp.id, ot.trip.id))
            row = schemas.TripBriefResponse.model_validate(ot.trip)
            row.relation = "opportunity"
            row.opportunity_id = opp.id
            row.opportunity_title = opp.title
            rows.append(row)
    for row in rows:
        row.title = _tr(db, row.title, lang)
        row.destination = _tr(db, row.destination, lang)
    return rows


@router.post("/contacts/{contact_id}/trips/{trip_id}", response_model=schemas.OpportunityResponse, status_code=201)
def link_trip_to_contact(
    contact_id: str,
    trip_id: str,
    data: Optional[schemas.ContactTripLink] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link a trip to a contact through one of its opportunities (or a new one)."""
    contact = ContactCRUD.get_by_id(db, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    data = data or schemas.ContactTripLink()
    if data.opportunity_id:
        opp = _get_opp(db, data.opportunity_id)
        if opp.contact_id != contact.id:
            raise HTTPException(status_code=422, detail="The opportunity belongs to another contact")
        crm_links.link_trip(db, opp, trip, user_id=current_user.id)
    else:
        title = (data.title or "").strip() or f"{trip.title or 'Trip'} – {crm_links.contact_name(contact)}"
        opp = crm_links.create_opportunity(db, contact=contact, title=title, source="Manual (contact)",
                                           user_id=current_user.id, trip=trip)
    db.refresh(opp)
    return _enrich_opp(db, opp)


# ─── Contact emails (Gmail / Outlook, see integrations/crm_mail.py) ─────
def _mailbox_info(row: Optional[models.CRMEmailSettings]) -> dict:
    from ...integrations import crm_mail

    return {
        "connected": bool(row and row.is_connected),
        "provider": row.provider if row else None,
        "email_address": row.email_address if row else None,
        "last_synced_at": row.last_synced_at.isoformat() if row and row.last_synced_at else None,
        "last_error": row.last_error if row else None,
        "gmail_configured": crm_mail.provider_configured("gmail"),
        "outlook_configured": crm_mail.provider_configured("outlook"),
    }


def _emails_for(db: Session, contact: models.Contact, current_user: User, opportunity_id: Optional[str], sync: bool) -> dict:
    from ...integrations import crm_mail

    row = db.query(models.CRMEmailSettings).filter(models.CRMEmailSettings.user_id == current_user.id).first()
    sync_error = None
    if sync and row is not None and row.is_connected and contact.email:
        try:
            crm_mail.sync_contact(db, row, contact, opportunity_id=opportunity_id)
        except crm_mail.MailError as exc:
            db.rollback()
            sync_error = str(exc)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            sync_error = f"Sync failed: {exc}"
        db.refresh(row)
    msgs = (
        db.query(models.CRMEmailMessage).filter(models.CRMEmailMessage.contact_id == contact.id)
        .order_by(models.CRMEmailMessage.sent_at.desc().nullslast()).limit(200).all()
    )
    owners = crm_links.users_by_id(db, [m.owner_user_id for m in msgs])
    out = []
    for m in msgs:
        r = schemas.CRMEmailMessageResponse.model_validate(m)
        r.owner_name = crm_links.user_name(owners.get(m.owner_user_id))
        out.append(r)
    return {"messages": out, "mailbox": _mailbox_info(row), "sync_error": sync_error, "contact_email": contact.email}


def _send_for(db: Session, contact: models.Contact, current_user: User, data: schemas.CRMEmailSendRequest,
              opportunity_id: Optional[str]) -> schemas.CRMEmailMessageResponse:
    from ...integrations import crm_mail

    if not (data.body or "").strip():
        raise HTTPException(status_code=400, detail="Write a message first")
    reply_to = None
    if data.reply_to_id:
        reply_to = db.query(models.CRMEmailMessage).filter(models.CRMEmailMessage.id == data.reply_to_id).first()
    try:
        msg = crm_mail.send_email(db, current_user, contact, data.subject, data.body,
                                  opportunity_id=opportunity_id or data.opportunity_id, reply_to=reply_to)
    except crm_mail.MailError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status, detail=str(exc))
    crm_links.touch_contact_opportunities(db, contact.id, only=opportunity_id or data.opportunity_id)
    crm_links.log_activity(db, contact.id, "email_sent", f"Email sent: {msg.subject}",
                           opportunity_id=opportunity_id or data.opportunity_id, user_id=current_user.id)
    out = schemas.CRMEmailMessageResponse.model_validate(msg)
    out.owner_name = crm_links.user_name(current_user)
    return out


@router.get("/contacts/{contact_id}/emails")
def list_contact_emails(contact_id: str, sync: bool = False, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    contact = ContactCRUD.get_by_id(db, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    return _emails_for(db, contact, current_user, None, sync)


@router.post("/contacts/{contact_id}/emails", response_model=schemas.CRMEmailMessageResponse, status_code=201)
def send_contact_email(contact_id: str, data: schemas.CRMEmailSendRequest, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    contact = ContactCRUD.get_by_id(db, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    return _send_for(db, contact, current_user, data, None)


@router.get("/opportunities/{opp_id}/emails")
def list_opportunity_emails(opp_id: str, sync: bool = False, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    opp = _get_opp(db, opp_id)
    if opp.contact is None:
        raise HTTPException(status_code=404, detail="This opportunity has no contact")
    return _emails_for(db, opp.contact, current_user, opp.id, sync)


@router.post("/opportunities/{opp_id}/emails", response_model=schemas.CRMEmailMessageResponse, status_code=201)
def send_opportunity_email(opp_id: str, data: schemas.CRMEmailSendRequest, db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user)):
    opp = _get_opp(db, opp_id)
    if opp.contact is None:
        raise HTTPException(status_code=404, detail="This opportunity has no contact")
    return _send_for(db, opp.contact, current_user, data, opp.id)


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
    """Same branded HTML template as before; the raw smtplib transmission
    (this service's third independent copy of it) now delegates to the one
    shared SMTP client (plan Step 19 — production hardening / email-sender
    consolidation)."""
    import html as _html

    # cf261126 inquiries (client feedback 26/11 B2): Artchitectours branding.
    # Company name and contact email come from Admin → Company & email settings
    # (site_settings "company"), then the configured sender; never hardcoded.
    try:
        from ...site_settings import company as _company_settings

        company = _company_settings()
    except Exception:  # noqa: BLE001 — settings unavailable: env fallbacks below
        company = {}
    brand = _html.escape(company.get("name") or "Artchitectours")
    from backend.brevo_services.app.integrations.identity import from_email

    contact_email = company.get("email") or from_email()
    contact_link = (
        f' | <a href="mailto:{_html.escape(contact_email, quote=True)}">{_html.escape(contact_email)}</a>'
        if contact_email else ""
    )
    year = datetime.now(timezone.utc).year
    # The admin types plain text in a textarea: escape it, then keep line breaks.
    body_html = _html.escape(body).replace(chr(10), "<br>")
    html_content = f"""<!DOCTYPE html>
<html>
<body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
  <div style="max-width: 600px; margin: 20px auto; padding: 20px; border: 1px solid #ddd; border-radius: 8px; background-color: #fff;">
    <div style="background-color: #0EA5B7; color: white; padding: 15px; text-align: center; border-radius: 6px 6px 0 0;">
      <h2 style="margin: 0; font-size: 1.4rem;">{brand}</h2>
    </div>
    <div style="padding: 24px; min-height: 150px; font-size: 1rem; color: #4B5563;">
      {body_html}
    </div>
    <div style="background-color: #f9f9f9; padding: 15px; text-align: center; font-size: 0.8rem; color: #777; border-top: 1px solid #eee; border-radius: 0 0 6px 6px;">
      This email was sent by the {brand} team. If you have questions, please contact us.<br>
      &copy; {year} {brand}. All rights reserved.{contact_link}
    </div>
  </div>
</body>
</html>
"""
    from backend.brevo_services.app.integrations.smtp import SMTPClient
    # From info@artchitectours.com, replies to the team inbox (identity.py).
    ok = SMTPClient.send(to=to_email, subject=subject, body=html_content)
    if ok:
        print(f"[CRM Reply] Successfully sent reply email to {to_email}")
    else:
        print(f"[CRM Reply Error] Failed to send reply email to {to_email}")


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

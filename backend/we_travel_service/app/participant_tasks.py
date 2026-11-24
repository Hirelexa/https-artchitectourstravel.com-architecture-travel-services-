"""Participant tasks after checkout (client feedback 02/11 #4).

The admin defines tasks per trip in four stages (trip wizard → "Participant
Tasks & Subfolders"). After a booking, the booking contact receives a private
link to the "My trip tasks" page on the Trips site (/my-trip/tasks/<token>),
where each traveller answers / uploads what is asked. Stages unlock:

  registration    → as soon as the booking exists
  post_deposit    → when the deposit (first payment) is received
  health_medical  → when the deposit is received
  pre_departure   → 30 days before departure

One email goes out per newly unlocked group of stages (templates
participant_tasks_registration / _post_deposit / _pre_departure, editable in
Admin → Email templates). Answers are stored in participant_task_responses and
shown in Admin → Manage trip → Participant tasks.

Uploaded documents (passports, medical forms…) are stored privately — never in
the public uploads folder — and served only through the booking's private link.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from . import models
from .config import settings

logger = logging.getLogger(__name__)

STAGES = [
    {"key": "registration", "label": "Registration", "unlockRule": "As soon as the booking is made"},
    {"key": "post_deposit", "label": "Post-deposit", "unlockRule": "When the deposit is received"},
    {"key": "health_medical", "label": "Health & Medical", "unlockRule": "When the deposit is received"},
    {"key": "pre_departure", "label": "Pre-departure", "unlockRule": "30 days before departure"},
]
STAGE_KEYS = [s["key"] for s in STAGES]
PRE_DEPARTURE_DAYS = int(os.getenv("PARTICIPANT_TASKS_PRE_DEPARTURE_DAYS", "30"))
# Email template per group of stages; the most advanced newly-unlocked group wins.
_GROUP_TEMPLATE = [
    ("pre_departure", ("pre_departure",), "participant_tasks_pre_departure"),
    ("post_deposit", ("post_deposit", "health_medical"), "participant_tasks_post_deposit"),
    ("registration", ("registration",), "participant_tasks_registration"),
]
TASK_TYPES = ("text", "textarea", "file", "checkbox", "select", "date")
PRIVATE_DIR = os.getenv(
    "PARTICIPANT_FILES_DIR",
    os.path.join(os.path.dirname(os.path.abspath(settings.UPLOAD_DIR)), "private_uploads", "participant_tasks"),
)
ALLOWED_FILE_EXT = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".heic", ".doc", ".docx"}
MAX_FILE_BYTES = 10 * 1024 * 1024


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def task_options(task: models.ParticipantTask) -> list:
    try:
        opts = json.loads(task.options) if task.options else []
        return [str(o) for o in opts if str(o).strip()] if isinstance(opts, list) else []
    except (ValueError, TypeError):
        return [o.strip() for o in str(task.options or "").split(",") if o.strip()]


def task_dict(task: models.ParticipantTask) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "stage": task.stage if task.stage in STAGE_KEYS else "registration",
        "is_mandatory": bool(task.is_mandatory),
        "task_type": task.task_type if task.task_type in TASK_TYPES else "text",
        "options": task_options(task),
    }


# ───────────────────────────────────────────── booking context

def booking_context(db: Session, booking: models.Booking):
    tour = db.query(models.Tour).filter(models.Tour.id == booking.tour_id).first() if booking.tour_id else None
    trip = db.query(models.Trip).filter(models.Trip.id == tour.trip_id).first() if tour else None
    contact = db.query(models.User).filter(models.User.id == booking.customer_id).first() if booking.customer_id else None
    return trip, tour, contact


def _deposit_received_at(db: Session, booking: models.Booking) -> Optional[datetime]:
    payments = (
        db.query(models.Payment)
        .filter(models.Payment.booking_id == booking.id, models.Payment.status == "completed")
        .order_by(models.Payment.created_at.asc())
        .all()
    )
    if payments:
        return _aware(payments[0].created_at) or _now()
    if (booking.deposit_paid or 0) > 0:
        return _aware(booking.created_at) or _now()
    return None


def stage_unlocks(db: Session, booking: models.Booking, tour: Optional[models.Tour]) -> dict:
    """{stage: {"unlocked": bool, "unlockedAt": iso|None}}"""
    cancelled = getattr(booking.status, "value", booking.status) == "cancelled"
    out = {k: {"unlocked": False, "unlockedAt": None} for k in STAGE_KEYS}
    if cancelled:
        return out
    created = _aware(booking.created_at) or _now()
    out["registration"] = {"unlocked": True, "unlockedAt": created.isoformat()}
    deposit_at = _deposit_received_at(db, booking)
    if deposit_at:
        for k in ("post_deposit", "health_medical"):
            out[k] = {"unlocked": True, "unlockedAt": deposit_at.isoformat()}
    departure = _aware(tour.departure_date) if tour else None
    if departure:
        opens = departure - timedelta(days=PRE_DEPARTURE_DAYS)
        if _now() >= opens:
            out["pre_departure"] = {"unlocked": True, "unlockedAt": max(opens, created).isoformat()}
    return out


def participants_of(booking: models.Booking, contact: Optional[models.User]) -> list:
    people = []
    for p in booking.participants or []:
        name = f"{p.first_name or ''} {p.last_name or ''}".strip() or (p.email or "Traveller")
        people.append({"key": p.id, "name": name, "email": p.email})
    if not people:
        people.append({
            "key": "booking",
            "name": (getattr(contact, "full_name", None) or getattr(contact, "email", None) or "Traveller"),
            "email": getattr(contact, "email", None),
        })
    return people


def ensure_link(db: Session, booking: models.Booking) -> models.ParticipantTaskLink:
    link = db.query(models.ParticipantTaskLink).filter(models.ParticipantTaskLink.booking_id == booking.id).first()
    if link is None:
        link = models.ParticipantTaskLink(booking_id=booking.id, token=secrets.token_urlsafe(24), notified_stages="[]")
        db.add(link)
        db.commit()
        db.refresh(link)
    return link


def tasks_url(token: str, lang: Optional[str] = None) -> str:
    base = (os.getenv("TRIPS_SITE_URL") or settings.TRIPS_SITE_URL or "").rstrip("/")
    return f"{base}/my-trip/tasks/{token}"


def file_url(token: str, stored_name: str) -> str:
    base = (settings.APP_URL or "").rstrip("/")
    return f"{base}/we-travel/api/v1/public/participant-tasks/{token}/files/{stored_name}"


def trip_tasks(db: Session, trip_id: str) -> list:
    return (
        db.query(models.ParticipantTask)
        .filter(models.ParticipantTask.trip_id == trip_id)
        .all()
    )


def _responses(db: Session, booking_id: str) -> list:
    return db.query(models.ParticipantTaskResponse).filter(models.ParticipantTaskResponse.booking_id == booking_id).all()


def _response_dict(r: models.ParticipantTaskResponse, token: Optional[str]) -> dict:
    url = r.file_url
    if url and token and not url.startswith("http"):
        url = file_url(token, url)
    return {
        "taskId": r.task_id,
        "participantKey": r.participant_key,
        "participantName": r.participant_name,
        "text": r.response_text,
        "fileUrl": url,
        "completed": bool(r.completed),
        "updatedAt": (_aware(r.updated_at) or _aware(r.created_at) or _now()).isoformat(),
    }


# ───────────────────────────────────────────── public "My trip tasks" page

def get_link(db: Session, token: str) -> Optional[models.ParticipantTaskLink]:
    if not token or len(token) < 16:
        return None
    return db.query(models.ParticipantTaskLink).filter(models.ParticipantTaskLink.token == token).first()


def public_view(db: Session, link: models.ParticipantTaskLink, lang: Optional[str] = None) -> Optional[dict]:
    booking = db.query(models.Booking).filter(models.Booking.id == link.booking_id).first()
    if booking is None:
        return None
    trip, tour, contact = booking_context(db, booking)
    if trip is None:
        return None
    unlocks = stage_unlocks(db, booking, tour)
    tasks = [task_dict(t) for t in trip_tasks(db, trip.id)]
    if lang and lang[:2] in ("es", "fr"):
        tasks = _translate_tasks(db, tasks, lang[:2])
    responses = [_response_dict(r, link.token) for r in _responses(db, booking.id)]
    stages = []
    for s in STAGES:
        stage_tasks = [t for t in tasks if t["stage"] == s["key"]]
        if not stage_tasks:
            continue
        stages.append({**s, **unlocks[s["key"]], "tasks": stage_tasks})
    departure = _aware(tour.departure_date) if tour else None
    return {
        "trip": {
            "title": trip.title,
            "slug": trip.slug,
            "image": trip.cover_image,
            "departureDate": departure.date().isoformat() if departure else None,
        },
        "booking": {
            "ref": f"#{booking.id[:8].upper()}",
            "contactName": getattr(contact, "full_name", None) or "",
            "cancelled": getattr(booking.status, "value", booking.status) == "cancelled",
        },
        "participants": [{"key": p["key"], "name": p["name"]} for p in participants_of(booking, contact)],
        "stages": stages,
        "responses": responses,
    }


def _translate_tasks(db: Session, tasks: list, lang: str) -> list:
    try:
        from .utils.translator import translate_texts_cached

        texts = [t["title"] for t in tasks] + [t["description"] for t in tasks if t.get("description")]
        texts += [o for t in tasks for o in t.get("options") or []]
        mapping = translate_texts_cached(db, texts, lang)
        for t in tasks:
            t["title"] = mapping.get(t["title"], t["title"])
            if t.get("description"):
                t["description"] = mapping.get(t["description"], t["description"])
            t["optionLabels"] = [mapping.get(o, o) for o in t.get("options") or []]
    except Exception:  # noqa: BLE001
        logger.exception("task translation failed")
    return tasks


class TaskError(ValueError):
    pass


def save_response(db: Session, link: models.ParticipantTaskLink, payload: dict) -> dict:
    booking = db.query(models.Booking).filter(models.Booking.id == link.booking_id).first()
    if booking is None:
        raise TaskError("Booking not found")
    trip, tour, contact = booking_context(db, booking)
    task = db.query(models.ParticipantTask).filter(models.ParticipantTask.id == str(payload.get("taskId") or "")).first()
    if task is None or trip is None or task.trip_id != trip.id:
        raise TaskError("Unknown task")
    stage = task.stage if task.stage in STAGE_KEYS else "registration"
    if not stage_unlocks(db, booking, tour)[stage]["unlocked"]:
        raise TaskError("This stage is not open yet")
    people = {p["key"]: p["name"] for p in participants_of(booking, contact)}
    key = str(payload.get("participantKey") or next(iter(people)))
    if key not in people:
        raise TaskError("Unknown traveller")
    row = (
        db.query(models.ParticipantTaskResponse)
        .filter(
            models.ParticipantTaskResponse.booking_id == booking.id,
            models.ParticipantTaskResponse.task_id == task.id,
            models.ParticipantTaskResponse.participant_key == key,
        )
        .first()
    )
    if row is None:
        row = models.ParticipantTaskResponse(booking_id=booking.id, task_id=task.id, participant_key=key)
        db.add(row)
    row.participant_name = people[key]
    text_value = payload.get("text")
    if text_value is not None:
        row.response_text = str(text_value)[:10000]
    stored = payload.get("fileName")
    if stored is not None:
        stored = os.path.basename(str(stored))
        if stored and not os.path.isfile(os.path.join(PRIVATE_DIR, stored)):
            raise TaskError("Uploaded file not found")
        row.file_url = stored or None
    has_value = bool((row.response_text or "").strip()) or bool(row.file_url)
    row.completed = bool(payload.get("completed", has_value)) and (has_value or task.task_type == "checkbox")
    row.updated_at = _now()
    db.commit()
    db.refresh(row)
    return _response_dict(row, link.token)


def store_private_file(link: models.ParticipantTaskLink, filename: str, contents: bytes) -> str:
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in ALLOWED_FILE_EXT:
        raise TaskError("File type not allowed (PDF, JPG, PNG, WEBP, HEIC, DOC, DOCX)")
    if len(contents) > MAX_FILE_BYTES:
        raise TaskError("File too large (max 10 MB)")
    os.makedirs(PRIVATE_DIR, exist_ok=True)
    stored = f"{link.booking_id[:8]}-{uuid.uuid4().hex}{ext}"
    with open(os.path.join(PRIVATE_DIR, stored), "wb") as fh:
        fh.write(contents)
    return stored


def private_file_path(link: models.ParticipantTaskLink, stored: str) -> Optional[str]:
    stored = os.path.basename(stored or "")
    if not stored.startswith(link.booking_id[:8] + "-"):
        return None
    path = os.path.join(PRIVATE_DIR, stored)
    return path if os.path.isfile(path) else None


# ───────────────────────────────────────────── admin view

def admin_view(db: Session, trip_id: str) -> dict:
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if trip is None:
        return {"stages": STAGES, "tasks": [], "bookings": []}
    tasks = [task_dict(t) for t in trip_tasks(db, trip_id)]
    tour_ids = [t.id for t in db.query(models.Tour).filter(models.Tour.trip_id == trip_id).all()]
    bookings = (
        db.query(models.Booking).filter(models.Booking.tour_id.in_(tour_ids)).order_by(models.Booking.created_at.desc()).all()
        if tour_ids else []
    )
    out = []
    for b in bookings:
        _trip, tour, contact = booking_context(db, b)
        link = ensure_link(db, b)
        responses = [_response_dict(r, link.token) for r in _responses(db, b.id)]
        people = participants_of(b, contact)
        unlocks = stage_unlocks(db, b, tour)
        open_tasks = [t for t in tasks if unlocks[t["stage"]]["unlocked"]]
        done = sum(
            1 for t in open_tasks for p in people
            if any(r["taskId"] == t["id"] and r["participantKey"] == p["key"] and r["completed"] for r in responses)
        )
        out.append({
            "bookingId": b.id,
            "bookingRef": f"#{b.id[:8].upper()}",
            "status": getattr(b.status, "value", b.status),
            "contactName": getattr(contact, "full_name", None) or "",
            "contactEmail": getattr(contact, "email", None) or "",
            "participants": [{"key": p["key"], "name": p["name"], "email": p.get("email")} for p in people],
            "link": tasks_url(link.token),
            "stages": unlocks,
            "notifiedStages": _notified(link),
            "responses": responses,
            "progress": {"done": done, "total": len(open_tasks) * len(people)},
        })
    return {"stages": STAGES, "tasks": tasks, "bookings": out}


# ───────────────────────────────────────────── notifications

def _notified(link: models.ParticipantTaskLink) -> list:
    try:
        data = json.loads(link.notified_stages or "[]")
        return [s for s in data if s in STAGE_KEYS] if isinstance(data, list) else []
    except (ValueError, TypeError):
        return []


def notify_unlocked(db: Session, booking: models.Booking, force: bool = False) -> dict:
    """Emails the booking contact about stages that unlocked and have tasks
    (once per stage; ``force`` re-sends the current state, e.g. admin "Resend")."""
    trip, tour, contact = booking_context(db, booking)
    if trip is None or contact is None or not getattr(contact, "email", None):
        return {"sent": False, "reason": "no trip/contact"}
    tasks = [task_dict(t) for t in trip_tasks(db, trip.id)]
    if not tasks:
        return {"sent": False, "reason": "trip has no participant tasks"}
    departure = _aware(tour.departure_date) if tour else None
    if departure and departure < _now() and not force:
        return {"sent": False, "reason": "trip already departed"}
    unlocks = stage_unlocks(db, booking, tour)
    link = ensure_link(db, booking)
    already = set(_notified(link))
    with_tasks = {t["stage"] for t in tasks}
    newly = [k for k in STAGE_KEYS if unlocks[k]["unlocked"] and k in with_tasks and (force or k not in already)]
    if not newly:
        return {"sent": False, "reason": "nothing new"}
    template_key = next(tpl for _g, stages, tpl in _GROUP_TEMPLATE if any(s in newly for s in stages))
    lang = (getattr(booking, "source_language", None) or "en")[:2]
    stage_titles = [t["title"] for t in tasks if t["stage"] in newly]
    if lang in ("es", "fr"):
        try:
            from .utils.translator import translate_texts_cached

            mapping = translate_texts_cached(db, stage_titles, lang)
            stage_titles = [mapping.get(x, x) for x in stage_titles]
        except Exception:  # noqa: BLE001
            pass
    from . import email_registry as reg

    url = tasks_url(link.token)
    button = {"en": "Open my trip tasks", "es": "Abrir mis tareas del viaje", "fr": "Ouvrir mes tâches"}.get(lang, "Open my trip tasks")
    variables = {
        "first_name": (getattr(contact, "full_name", "") or "").split(" ")[0],
        "trip_name": trip.title,
        "departure_date": departure.strftime("%d %b %Y") if departure else "",
        "tasks_link": url,
        "tasks_button": reg.button_html(button, url),
        "stage_tasks": reg.bullet_list(stage_titles),
    }
    res = reg.resolve(db, template_key, lang, variables)
    if res == reg.DISABLED or not isinstance(res, tuple):
        return {"sent": False, "reason": "email disabled in Admin → Email templates"}
    from .services import EmailService

    ok = EmailService._send(contact.email, res[0], res[1])
    if ok:
        link.notified_stages = json.dumps(sorted(already | set(newly)))
        db.commit()
    return {"sent": bool(ok), "stages": newly, "template": template_key, "link": url}


def send_stage_unlock_notifications(db: Session) -> dict:
    """Scheduled job: every upcoming booking on a trip with tasks gets the email
    for stages that unlocked since the last run (mainly pre-departure, 30 days
    before departure; registration/deposit emails also go out from the booking
    and payment hooks)."""
    sent = 0
    trip_ids = [r[0] for r in db.query(models.ParticipantTask.trip_id).distinct().all() if r[0]]
    if not trip_ids:
        return {"sent": 0}
    tours = db.query(models.Tour).filter(models.Tour.trip_id.in_(trip_ids)).all()
    now = _now()
    tour_ids = [t.id for t in tours if t.departure_date and (_aware(t.departure_date) or now) >= now]
    if not tour_ids:
        return {"sent": 0}
    bookings = db.query(models.Booking).filter(models.Booking.tour_id.in_(tour_ids)).all()
    for b in bookings:
        if getattr(b.status, "value", b.status) in ("cancelled", "pending"):
            continue
        try:
            if notify_unlocked(db, b).get("sent"):
                sent += 1
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("participant task notification failed for booking %s", b.id)
    return {"sent": sent}


def on_booking_event(db: Session, booking_id: str) -> None:
    """Hook for booking confirmation / payment received. Never raises."""
    try:
        booking = db.query(models.Booking).filter(models.Booking.id == booking_id).first()
        if booking is not None:
            notify_unlocked(db, booking)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("participant task hook failed for booking %s", booking_id)

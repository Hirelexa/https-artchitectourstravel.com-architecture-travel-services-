"""Participant tasks (client feedback 02/11 #4) — see app/participant_tasks.py.

Admin (mounted under /api/v1/trips):
  GET  /{trip_id}/task-responses                       answers per booking / traveller
  POST /{trip_id}/bookings/{booking_id}/task-link/send (re)send the "My trip tasks" email

Public, capability = the booking's private token (mounted under /api/v1/public/participant-tasks):
  GET  /{token}?lang=            the page data (trip, travellers, unlocked stages, tasks, answers)
  POST /{token}/responses        save one answer {taskId, participantKey, text?, fileName?, completed?}
  POST /{token}/upload           upload a document (multipart "file") → {fileName, url}
  GET  /{token}/files/{name}     download a document uploaded through this link
"""
from typing import Optional

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ...db_config import get_db
from ...middleware.auth import get_current_user
from ...models import Booking, Trip, Tour, User
from ... import participant_tasks as pt

admin_router = APIRouter()
public_router = APIRouter()


@admin_router.get("/{trip_id}/task-responses")
def trip_task_responses(trip_id: str, tour_id: str | None = None, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if not db.query(Trip).filter(Trip.id == trip_id).first():
        raise HTTPException(status_code=404, detail="Trip not found")
    return pt.admin_view(db, trip_id, tour_id=tour_id)


@admin_router.post("/{trip_id}/bookings/{booking_id}/task-link/send")
def resend_task_link(trip_id: str, booking_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    booking = db.query(Booking).filter(Booking.id == booking_id).first()
    tour = db.query(Tour).filter(Tour.id == booking.tour_id).first() if booking else None
    if booking is None or tour is None or tour.trip_id != trip_id:
        raise HTTPException(status_code=404, detail="Booking not found for this trip")
    result = pt.notify_unlocked(db, booking, force=True)
    link = pt.tasks_url(pt.ensure_link(db, booking).token)
    return {"sent": bool(result.get("sent")), "link": link, "detail": result.get("reason")}


def _link_or_404(db: Session, token: str):
    link = pt.get_link(db, token)
    if link is None:
        raise HTTPException(status_code=404, detail="This link is not valid")
    return link


@public_router.get("/{token}")
def public_tasks(token: str, lang: Optional[str] = None, db: Session = Depends(get_db)):
    data = pt.public_view(db, _link_or_404(db, token), lang)
    if data is None:
        raise HTTPException(status_code=404, detail="This link is not valid")
    return data


@public_router.post("/{token}/responses")
def public_save_response(token: str, payload: dict = Body(...), db: Session = Depends(get_db)):
    link = _link_or_404(db, token)
    try:
        return pt.save_response(db, link, payload)
    except pt.TaskError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@public_router.post("/{token}/upload")
async def public_upload(token: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    link = _link_or_404(db, token)
    contents = await file.read(pt.MAX_FILE_BYTES + 1)
    try:
        stored = pt.store_private_file(link, file.filename or "", contents)
    except pt.TaskError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"fileName": stored, "url": pt.file_url(link.token, stored)}


@public_router.get("/{token}/files/{name}")
def public_file(token: str, name: str, db: Session = Depends(get_db)):
    link = _link_or_404(db, token)
    path = pt.private_file_path(link, name)
    if path is None:
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path, headers={"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"})

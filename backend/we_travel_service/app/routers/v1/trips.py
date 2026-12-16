import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from typing import List, Optional

from ...db_config import get_db
from ... import schemas
from ...crud import TripCRUD, ItineraryCRUD, BookingCRUD, _participant_to_response
from ...services import TripService, EmailService
from ...middleware.auth import get_current_user, require_staff, is_staff_user
from ...models import User, UserRole
from ...realtime.publisher import enqueue_and_broadcast

logger = logging.getLogger(__name__)

router = APIRouter()


def _trip_event_payload(trip) -> dict:
    status_val = trip.status.value if hasattr(trip.status, "value") else str(trip.status) if trip.status else None
    return {
        "id": trip.id,
        "title": trip.title,
        "slug": trip.slug,
        "destination": trip.destination,
        "status": status_val,
        "cover_image": trip.cover_image,
        "start_date": trip.start_date.isoformat() if trip.start_date else None,
        "end_date": trip.end_date.isoformat() if trip.end_date else None,
    }


@router.post("", response_model=schemas.TripResponse, status_code=201)
def create_trip(
    data: schemas.TripCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        trip = TripService.create_trip(db, data)
    except HTTPException:
        # e.g. 409 "Trip ID … is already used by trip …" (platform tests 25/11 #1.4)
        raise
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail=f"Could not create trip — check that the selected destination still exists ({e.orig})",
        )
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to create trip: {e}")
    # Notifies trip-service/tours_service (webhook) and this service's own admin
    # UI (local SSE broadcast) so the new trip appears everywhere instantly.
    try:
        enqueue_and_broadcast(db, "trip.created", _trip_event_payload(trip))
    except Exception as e:
        logger.warning("enqueue_and_broadcast trip.created failed: %s", e)
    return TripCRUD.with_trip_type(trip)


@router.get("", response_model=List[schemas.TripResponse])
def list_trips(skip: int = 0, limit: int = 100, lang: Optional[str] = None, db: Session = Depends(get_db)):
    safe_limit = min(limit, 5000) if limit > 0 else 100
    try:
        trips = TripCRUD.get_all(db, skip=skip, limit=safe_limit)
        # trip_type = the shared catalogue / open / past rule (#1.1)
        for t in trips:
            TripCRUD.with_trip_type(t)
        if lang and str(lang).strip().lower() not in ("en", "eng", "english"):
            try:
                from ...utils.translator import translate_trip_list_item
                data = [schemas.TripResponse.model_validate(t).model_dump() for t in trips]
                return [translate_trip_list_item(db, item, lang) for item in data]
            except Exception as e:
                logger.warning("Trip list translation failed for lang %s: %s", lang, e)
        return trips
    except Exception as e:
        logger.exception("Failed to list trips: %s", e)
        raise HTTPException(status_code=500, detail=f"Failed to list trips: {e}")


@router.get("/categories", response_model=List[str])
def list_trip_categories(db: Session = Depends(get_db)):
    from ...models import Trip
    categories = db.query(Trip.category).filter(Trip.category.isnot(None)).distinct().all()
    return [c[0] for c in categories if c[0]]


@router.get("/{trip_id}", response_model=schemas.TripResponse)
def get_trip(trip_id: str, lang: Optional[str] = None, db: Session = Depends(get_db)):
    try:
        trip = TripCRUD.get_by_id(db, trip_id)
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found")
        TripCRUD.with_trip_type(trip)
        if lang:
            from ...utils.translator import translate_trip_detail
            data = schemas.TripResponse.model_validate(trip).model_dump()
            return translate_trip_detail(db, data, lang)
        return trip
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to get trip %s: %s", trip_id, e)
        raise HTTPException(status_code=500, detail=f"Failed to get trip: {e}")


@router.put("/{trip_id}", response_model=schemas.TripResponse)
def update_trip(
    trip_id: str,
    data: schemas.TripUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    trip = TripCRUD.get_by_id(db, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    trip = TripService.update_trip(db, trip, data.model_dump(exclude_none=True))
    # If the English translatable content changed, flag the stored ES/FR versions
    # stale and refresh them in the background — the last good version keeps
    # serving meanwhile. No-op for trips with no stored translations.
    try:
        from ...utils.trip_translation import mark_stale_if_source_changed
        mark_stale_if_source_changed(db, trip, background_tasks)
    except Exception:  # noqa: BLE001
        logger.exception("trip %s translation staleness check failed", trip_id)
    try:
        enqueue_and_broadcast(db, "trip.updated", _trip_event_payload(trip))
    except Exception as e:
        logger.warning("enqueue_and_broadcast trip.updated failed: %s", e)
    return TripCRUD.with_trip_type(trip)


@router.get("/{trip_id}/preview-link")
def get_trip_preview_link(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Signed link to see a draft / unpublished trip on the trips site
    (platform tests 25/11 #1.5). Staff only; valid 7 days."""
    trip = TripCRUD.get_by_id(db, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    from ...crud import _ensure_trip_slug
    from ...trip_preview import make_preview_token
    from ...config import settings

    slug = _ensure_trip_slug(db, trip)
    token, expires = make_preview_token(trip.id)
    from ...public_urls import trips_site_base

    site = trips_site_base()
    return {
        "trip_id": trip.id,
        "slug": slug,
        "token": token,
        "expires_at": expires,
        "path": f"/trips/{slug}?preview={token}",
        "url": f"{site}/trips/{slug}?preview={token}" if site else None,
    }


@router.delete("/{trip_id}", status_code=204)
def delete_trip(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    trip = TripCRUD.get_by_id(db, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    deleted_id = trip.id
    TripCRUD.delete(db, trip)
    enqueue_and_broadcast(db, "trip.deleted", {"id": deleted_id})


@router.post("/{trip_id}/publish", response_model=schemas.TripResponse)
def publish_trip(
    trip_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    trip = TripCRUD.get_by_id(db, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    # Publish = visible immediately (client feedback 05/12 #21): the status is
    # committed first and the response returns at once. The Spanish / French
    # versions are generated afterwards in the background; until that run fully
    # succeeds translations_ready stays False and the sites translate on the fly
    # (public_tours falls back to the live translator when no stored version
    # exists). It used to translate synchronously (free MT endpoints, 8-25 s
    # timeouts) and refuse to publish (409) on any failure, which left the trip
    # a draft. A failed language can be retried with POST /trips/{id}/translations.
    trip, should_notify = TripService.publish_trip(db, trip_id)
    try:
        enqueue_and_broadcast(db, "trip.updated", _trip_event_payload(trip))
    except Exception as e:  # noqa: BLE001
        logger.warning("enqueue_and_broadcast trip.updated failed: %s", e)
    if should_notify:
        background_tasks.add_task(EmailService.notify_new_trip_background, trip.id)
    from ...utils.trip_translation import regenerate_trip_translations_by_id
    background_tasks.add_task(regenerate_trip_translations_by_id, trip.id)
    return TripCRUD.with_trip_type(trip)


@router.get("/{trip_id}/translations")
def get_trip_translations(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Stored ES/FR versions + per-language status (ready | failed | stale | pending)."""
    if not TripCRUD.get_by_id(db, trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    from ...utils.trip_translation import list_trip_translations
    return {"trip_id": trip_id, "translations": list_trip_translations(db, trip_id)}


@router.post("/{trip_id}/translations")
def generate_trip_translations(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """(Re)generate and store the ES/FR versions now — used to retry a failed
    publish or to backfill an already-published trip. Does not change trip status."""
    trip = TripCRUD.get_by_id(db, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    from ...utils.trip_translation import regenerate_trip_translations
    results = regenerate_trip_translations(db, trip)
    if all(results.values()):
        TripCRUD.update(db, trip, {"translations_ready": True})
    return {"trip_id": trip_id, "results": results}


@router.post("/{trip_id}/packages", response_model=schemas.TripPackageResponse, status_code=201)
def add_package(
    trip_id: str,
    data: schemas.TripPackageCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not TripCRUD.get_by_id(db, trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    return TripCRUD.add_package(db, trip_id, data)


@router.put("/{trip_id}/packages/{package_id}", response_model=schemas.TripPackageResponse)
def update_package(
    trip_id: str,
    package_id: str,
    data: schemas.TripPackageUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    package = TripCRUD.get_package(db, trip_id, package_id)
    if not package:
        raise HTTPException(status_code=404, detail="Package not found")
    return TripCRUD.update_package(db, package, data)


@router.delete("/{trip_id}/packages/{package_id}", status_code=204)
def delete_package(
    trip_id: str,
    package_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    package = TripCRUD.get_package(db, trip_id, package_id)
    if not package:
        raise HTTPException(status_code=404, detail="Package not found")
    TripCRUD.delete_package(db, package)


@router.get("/{trip_id}/tasks", response_model=List[schemas.ParticipantTaskResponse])
def list_tasks(trip_id: str, db: Session = Depends(get_db)):
    """Tasks in admin order: stage, drag & drop position, title (#2.1)."""
    if not TripCRUD.get_by_id(db, trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    return TripCRUD.list_tasks(db, trip_id)


@router.put("/{trip_id}/tasks/reorder", response_model=List[schemas.ParticipantTaskResponse])
def reorder_tasks(
    trip_id: str,
    data: schemas.ParticipantTaskReorder,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Drag & drop of participant tasks (platform tests 25/11 #2.1): `ids` in
    their new order inside one stage; with `stage`, they are moved there too.
    Declared before PUT /{trip_id}/tasks/{task_id} so "reorder" isn't a task id."""
    if not TripCRUD.get_by_id(db, trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    return TripCRUD.reorder_tasks(db, trip_id, data.ids, data.stage)


@router.post("/{trip_id}/tasks", response_model=schemas.ParticipantTaskResponse, status_code=201)
def add_task(
    trip_id: str,
    data: schemas.ParticipantTaskCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not TripCRUD.get_by_id(db, trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    return TripCRUD.add_task(db, trip_id, data)


@router.put("/{trip_id}/tasks/{task_id}", response_model=schemas.ParticipantTaskResponse)
def update_task(
    trip_id: str,
    task_id: str,
    data: schemas.ParticipantTaskUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not TripCRUD.get_by_id(db, trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    task = TripCRUD.get_task(db, trip_id, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return TripCRUD.update_task(db, task, data.model_dump(exclude_unset=True))


@router.delete("/{trip_id}/tasks/{task_id}", status_code=204)
def delete_task(
    trip_id: str,
    task_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not TripCRUD.get_by_id(db, trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    task = TripCRUD.get_task(db, trip_id, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    TripCRUD.delete_task(db, task)


@router.post("/{trip_id}/itinerary", response_model=schemas.ItineraryResponse, status_code=201)
def add_itinerary_day(
    trip_id: str,
    data: schemas.ItineraryCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not TripCRUD.get_by_id(db, trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    return ItineraryCRUD.create(db, trip_id, data.model_dump())


@router.get("/{trip_id}/itinerary", response_model=List[schemas.ItineraryResponse])
def get_itinerary(trip_id: str, db: Session = Depends(get_db)):
    if not TripCRUD.get_by_id(db, trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    return ItineraryCRUD.get_by_trip(db, trip_id)


@router.put("/{trip_id}/itinerary/reorder", response_model=List[schemas.ItineraryResponse])
def reorder_itinerary_days(
    trip_id: str,
    data: schemas.ItineraryReorder,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Itinerary days of the trip wizard in a new order (drag & drop or ↑/↓).
    Declared before PUT /{trip_id}/itinerary/{itinerary_id} so "reorder" is not
    read as a day id."""
    if not TripCRUD.get_by_id(db, trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    try:
        return ItineraryCRUD.reorder(db, trip_id, data.ids)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.put("/{trip_id}/itinerary/{itinerary_id}", response_model=schemas.ItineraryResponse)
def update_itinerary_day(
    trip_id: str,
    itinerary_id: str,
    data: schemas.ItineraryUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not TripCRUD.get_by_id(db, trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    item = ItineraryCRUD.get_by_id(db, trip_id, itinerary_id)
    if not item:
        raise HTTPException(status_code=404, detail="Itinerary day not found")
    return ItineraryCRUD.update(db, item, data.model_dump(exclude_unset=True))


@router.delete("/{trip_id}/itinerary/{itinerary_id}", status_code=204)
def delete_itinerary_day(
    trip_id: str,
    itinerary_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not TripCRUD.get_by_id(db, trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    item = ItineraryCRUD.get_by_id(db, trip_id, itinerary_id)
    if not item:
        raise HTTPException(status_code=404, detail="Itinerary day not found")
    ItineraryCRUD.delete(db, item)


def _require_staff_user(current_user: User):
    # Trip summary, bookings and participants: Master and Staff Users (the
    # Dashboard -> Bookings view uses them). Customers are refused.
    if not is_staff_user(current_user):
        raise HTTPException(status_code=403, detail="Admin Portal access required")


@router.get("/{trip_id}/summary", response_model=schemas.TripSummaryResponse)
def get_trip_summary(
    trip_id: str,
    tour_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_staff_user(current_user)
    trip = TripCRUD.get_by_id(db, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    agg = BookingCRUD.get_trip_summary(db, trip_id, tour_id=tour_id)
    return schemas.TripSummaryResponse(
        id=trip.id,
        title=trip.title,
        destination=trip.destination,
        cover_image=trip.cover_image,
        start_date=trip.start_date,
        end_date=trip.end_date,
        status=trip.status.value if trip.status else None,
        **agg,
    )


@router.get("/{trip_id}/bookings", response_model=List[schemas.BookingResponse])
def get_trip_bookings(
    trip_id: str,
    status: Optional[str] = None,
    tour_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_staff_user(current_user)
    if not TripCRUD.get_by_id(db, trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    bookings = BookingCRUD.get_by_trip(db, trip_id, status=status, tour_id=tour_id)
    result = []
    for b in bookings:
        row = schemas.BookingResponse.model_validate(b)
        row.package_name = b.package.name if b.package else None
        result.append(row)
    return result


@router.get("/{trip_id}/participants", response_model=List[schemas.BookingParticipantResponse])
def get_trip_participants(
    trip_id: str,
    search: Optional[str] = None,
    tour_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_staff_user(current_user)
    if not TripCRUD.get_by_id(db, trip_id):
        raise HTTPException(status_code=404, detail="Trip not found")
    participants = BookingCRUD.get_participants_by_trip(db, trip_id, search=search, tour_id=tour_id)
    return [_participant_to_response(p) for p in participants]

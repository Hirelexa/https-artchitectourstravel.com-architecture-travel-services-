from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from typing import List, Optional

from ...db_config import get_db
from ... import schemas
from ...crud import TourCRUD, DestinationCRUD
from ...services import GuideService, DestinationService
from ...middleware.auth import get_current_user
from ...models import User
from ...realtime.publisher import enqueue_and_broadcast

router = APIRouter()


def _tour_event_payload(tour) -> dict:
    return {
        "id": tour.id,
        "trip_id": tour.trip_id,
        "departure_date": tour.departure_date.isoformat() if tour.departure_date else None,
        "return_date": tour.return_date.isoformat() if tour.return_date else None,
        "status": tour.status,
        "available_slots": tour.available_slots,
        "booked_slots": tour.booked_slots,
    }


def _destination_event_payload(dest) -> dict:
    return {
        "id": dest.id,
        "name": getattr(dest, "name", None),
        "country": getattr(dest, "country", None),
        "destination_type": getattr(dest, "destination_type", None),
    }


@router.post("", response_model=schemas.TourResponse, status_code=201)
def create_tour(
    data: schemas.TourCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tour = TourCRUD.create(db, data.model_dump())
    # Notifies tours_service (webhook) and this service's own admin UI (local SSE
    # broadcast) so the new tour appears everywhere instantly.
    enqueue_and_broadcast(db, "tour.created", _tour_event_payload(tour))
    return tour


@router.get("", response_model=List[schemas.TourResponse])
def list_tours(
    skip: int = 0,
    limit: int = 100,
    status: Optional[str] = None,
    trip_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    tours = TourCRUD.get_all(db, skip=skip, limit=limit, status=status, trip_id=trip_id)

    from ...models import Trip
    trip_ids = {t.trip_id for t in tours if t.trip_id}
    trips_by_id = {}
    if trip_ids:
        trips_by_id = {t.id: t for t in db.query(Trip).filter(Trip.id.in_(trip_ids)).all()}

    result = []
    for tour in tours:
        trip = trips_by_id.get(tour.trip_id)
        result.append(schemas.TourResponse(
            id=tour.id,
            trip_id=tour.trip_id,
            departure_date=tour.departure_date,
            return_date=tour.return_date,
            status=tour.status,
            available_slots=tour.available_slots,
            booked_slots=tour.booked_slots,
            guide_id=tour.guide_id,
            trip_title=trip.title if trip else None,
            trip_destination=trip.destination if trip else None,
        ))
    return result


# ─── Destinations ────────────────────────────────────────
# Registered before "/{tour_id}" so "/destinations" isn't shadowed by it.
@router.post("/destinations", response_model=schemas.DestinationResponse, status_code=201,
             tags=["Destinations"])
def create_destination(
    data: schemas.DestinationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    dest = DestinationService.create_destination(db, data.model_dump())
    enqueue_and_broadcast(db, "destination.created", _destination_event_payload(dest))
    return dest


@router.get("/destinations", response_model=List[schemas.DestinationResponse], tags=["Destinations"])
def list_destinations(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    return DestinationCRUD.get_all(db, skip=skip, limit=limit)


@router.put("/destinations/{destination_id}", response_model=schemas.DestinationResponse, tags=["Destinations"])
def update_destination(
    destination_id: str,
    data: schemas.DestinationUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    dest = DestinationCRUD.get_by_id(db, destination_id)
    if not dest:
        raise HTTPException(status_code=404, detail="Destination not found")
    dest = DestinationCRUD.update(db, dest, data.model_dump(exclude_none=True))
    enqueue_and_broadcast(db, "destination.updated", _destination_event_payload(dest))
    return dest


@router.delete("/destinations/{destination_id}", status_code=204, tags=["Destinations"])
def delete_destination(
    destination_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    dest = DestinationCRUD.get_by_id(db, destination_id)
    if not dest:
        raise HTTPException(status_code=404, detail="Destination not found")
    deleted_id = dest.id
    try:
        DestinationCRUD.delete(db, dest)
        enqueue_and_broadcast(db, "destination.deleted", {"id": deleted_id})
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Cannot delete: this destination is linked to one or more trips.",
        )


@router.get("/{tour_id}", response_model=schemas.TourResponse)
def get_tour(tour_id: str, db: Session = Depends(get_db)):
    tour = TourCRUD.get_by_id(db, tour_id)
    if not tour:
        raise HTTPException(status_code=404, detail="Tour not found")
    return tour


@router.put("/{tour_id}", response_model=schemas.TourResponse)
def update_tour(
    tour_id: str,
    data: schemas.TourUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tour = TourCRUD.get_by_id(db, tour_id)
    if not tour:
        raise HTTPException(status_code=404, detail="Tour not found")
    tour = TourCRUD.update(db, tour, data.model_dump(exclude_none=True))
    enqueue_and_broadcast(db, "tour.updated", _tour_event_payload(tour))
    return tour


@router.delete("/{tour_id}", status_code=204)
def delete_tour(
    tour_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tour = TourCRUD.get_by_id(db, tour_id)
    if not tour:
        raise HTTPException(status_code=404, detail="Tour not found")
    deleted_id = tour.id
    TourCRUD.delete(db, tour)
    enqueue_and_broadcast(db, "tour.deleted", {"id": deleted_id})


@router.post("/{tour_id}/assign-guide", response_model=schemas.GuideAssignmentResponse, status_code=201)
def assign_guide(
    tour_id: str,
    data: schemas.AssignGuideRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return GuideService.assign_guide(db, tour_id=tour_id, guide_id=data.guide_id)

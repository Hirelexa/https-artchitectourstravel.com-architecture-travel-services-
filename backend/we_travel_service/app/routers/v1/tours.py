from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from typing import List, Optional

from ...db_config import get_db
from ... import schemas
from ...crud import TourCRUD, DestinationCRUD, TripCRUD
from ...services import GuideService, DestinationService, TripService, EmailService
from ...middleware.auth import get_current_user
from ...models import User, TripStatus

router = APIRouter()


@router.post("", response_model=schemas.TourResponse, status_code=201)
def create_tour(
    data: schemas.TourCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Scheduling a real departure from the CRM calendar means the trip is meant
    # to go live — otherwise it stays DRAFT and the public /tours listing (which
    # excludes drafts) silently drops the trip and every departure just added.
    trip = TripCRUD.get_by_id(db, data.trip_id)
    if trip and trip.status == TripStatus.DRAFT:
        trip, should_notify = TripService.publish_trip(db, trip.id)
        if should_notify:
            background_tasks.add_task(EmailService.notify_new_trip_background, trip.id)
    return TourCRUD.create(db, data.model_dump())


@router.get("", response_model=List[schemas.TourResponse])
def list_tours(
    skip: int = 0,
    limit: int = 100,
    status: Optional[str] = None,
    trip_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    return TourCRUD.get_all(db, skip=skip, limit=limit, status=status, trip_id=trip_id)


# ─── Destinations ────────────────────────────────────────
# Registered before "/{tour_id}" so "/destinations" isn't shadowed by it.
@router.post("/destinations", response_model=schemas.DestinationResponse, status_code=201,
             tags=["Destinations"])
def create_destination(
    data: schemas.DestinationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return DestinationService.create_destination(db, data.model_dump())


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
    return DestinationCRUD.update(db, dest, data.model_dump(exclude_none=True))


@router.delete("/destinations/{destination_id}", status_code=204, tags=["Destinations"])
def delete_destination(
    destination_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    dest = DestinationCRUD.get_by_id(db, destination_id)
    if not dest:
        raise HTTPException(status_code=404, detail="Destination not found")
    try:
        DestinationCRUD.delete(db, dest)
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
    return TourCRUD.update(db, tour, data.model_dump(exclude_none=True))


@router.delete("/{tour_id}", status_code=204)
def delete_tour(
    tour_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tour = TourCRUD.get_by_id(db, tour_id)
    if not tour:
        raise HTTPException(status_code=404, detail="Tour not found")
    TourCRUD.delete(db, tour)


@router.post("/{tour_id}/assign-guide", response_model=schemas.GuideAssignmentResponse, status_code=201)
def assign_guide(
    tour_id: str,
    data: schemas.AssignGuideRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return GuideService.assign_guide(db, tour_id=tour_id, guide_id=data.guide_id)

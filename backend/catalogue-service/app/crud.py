import uuid
from typing import List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import and_
from . import models, schemas

def get_destinations(db: Session) -> List[models.Destination]:
    return db.query(models.Destination).all()

def create_destination(db: Session, dest: schemas.DestinationCreateSchema) -> models.Destination:
    db_dest = models.Destination(**dest.dict())
    db.add(db_dest)
    db.commit()
    db.refresh(db_dest)
    return db_dest

def get_trips(
    db: Session,
    destination_slug: Optional[str] = None,
    difficulty: Optional[str] = None,
    max_duration: Optional[int] = None
) -> List[models.Trip]:
    query = db.query(models.Trip)
    if destination_slug:
        query = query.join(models.Destination).filter(models.Destination.slug == destination_slug)
    if difficulty:
        query = query.filter(models.Trip.difficulty_level == difficulty)
    if max_duration:
        query = query.filter(models.Trip.duration_days <= max_duration)
    return query.all()

def get_trip_by_slug(db: Session, slug: str) -> Optional[models.Trip]:
    return db.query(models.Trip).filter(models.Trip.slug == slug).first()

def get_trip(db: Session, trip_id: uuid.UUID) -> Optional[models.Trip]:
    return db.query(models.Trip).filter(models.Trip.id == trip_id).first()

def create_trip(db: Session, trip: schemas.TripCreateSchema) -> models.Trip:
    db_trip = models.Trip(**trip.dict())
    db.add(db_trip)
    db.commit()
    db.refresh(db_trip)
    return db_trip

def create_departure(db: Session, dep: schemas.DepartureCreateSchema) -> models.Departure:
    db_dep = models.Departure(**dep.dict())
    db.add(db_dep)
    db.commit()
    db.refresh(db_dep)
    return db_dep

def get_departure(db: Session, departure_id: uuid.UUID) -> Optional[models.Departure]:
    return db.query(models.Departure).filter(models.Departure.id == departure_id).first()

def update_departure_slots(db: Session, departure_id: uuid.UUID, slots_count: int) -> Optional[models.Departure]:
    db_dep = get_departure(db, departure_id)
    if not db_dep:
        return None
    db_dep.booked_slots += slots_count
    if db_dep.booked_slots >= db_dep.max_slots:
        db_dep.status = "sold_out"
    else:
        db_dep.status = "active"
    db.commit()
    db.refresh(db_dep)
    return db_dep

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from .. import crud, schemas
from ..db_config import get_db

router = APIRouter()

# --- Trips ---
@router.post("/trips", response_model=schemas.TripResponse)
def create_trip(trip: schemas.TripCreate, db: Session = Depends(get_db)):
    return crud.create_trip(db=db, trip=trip)

@router.get("/trips", response_model=List[schemas.TripResponse])
def read_trips(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    return crud.get_trips(db, skip=skip, limit=limit)

# --- Trip Packages ---
@router.post("/trips/{trip_id}/packages", response_model=schemas.TripPackageResponse)
def add_trip_package(trip_id: str, package: schemas.TripPackageCreate, db: Session = Depends(get_db)):
    return crud.add_package_to_trip(db=db, trip_id=trip_id, package=package)

# --- Trip Tasks ---
@router.post("/trips/{trip_id}/tasks", response_model=schemas.ParticipantTaskResponse)
def add_trip_task(trip_id: str, task: schemas.ParticipantTaskCreate, db: Session = Depends(get_db)):
    return crud.add_task_to_trip(db=db, trip_id=trip_id, task=task)

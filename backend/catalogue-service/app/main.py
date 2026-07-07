from datetime import date, timedelta
from dotenv import load_dotenv
load_dotenv()
from typing import List, Optional
import uuid
from fastapi import FastAPI, Depends, HTTPException, Header, status, File, UploadFile
from sqlalchemy.orm import Session
from backend.database import init_db, get_db, SessionLocal
from . import schemas, crud, models
from .cloudinary_utils import upload_images_to_cloudinary


app = FastAPI(title="Catalogue Service", version="1.0.0")

@app.on_event("startup")
def startup_event():
    init_db()
    # Seed initial test data if empty
    db = SessionLocal()
    try:
        if not crud.get_destinations(db):
            # Create a destination
            dest = crud.create_destination(db, schemas.DestinationCreateSchema(
                name="Swiss Alps",
                slug="swiss-alps",
                country="Switzerland",
                description="Beautiful alpine valleys and peaks",
                image_url="http://example.com/swiss.jpg"
            ))
            # Create a trip
            trip = crud.create_trip(db, schemas.TripCreateSchema(
                destination_id=dest.id,
                title="Swiss Peaks & Passes",
                slug="swiss-peaks-and-passes",
                description="8 days of alpine hiking",
                duration_days=8,
                itinerary=["Day 1: Arrival in Geneva", "Day 2: Hike to Zermatt", "Day 3: Matterhorn Views", "Day 4: Glacier Express", "Day 5: Interlaken Hike", "Day 6: Jungfrau Climb", "Day 7: Grindelwald Loop", "Day 8: Departure"],
                inclusions=["All accommodation", "Breakfast and dinner", "Guide fees"],
                exclusions=["Flights to Geneva", "Lunch", "Personal travel insurance"],
                difficulty_level="moderate"
            ))
            # Create a departure
            crud.create_departure(db, schemas.DepartureCreateSchema(
                trip_id=trip.id,
                start_date=date.today() + timedelta(days=30),
                end_date=date.today() + timedelta(days=38),
                base_price=2499.0,
                deposit_amount=500.0,
                max_slots=12
            ))
    finally:
        db.close()

def require_admin(x_user_roles: Optional[str] = Header(None)):
    if not x_user_roles or "admin" not in x_user_roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin authorization required")

@app.get("/api/v1/catalogue/destinations", response_model=List[schemas.DestinationResponseSchema])
def get_destinations(db: Session = Depends(get_db)):
    return crud.get_destinations(db)

@app.post("/api/v1/catalogue/destinations", response_model=schemas.DestinationResponseSchema, status_code=status.HTTP_201_CREATED)
def create_destination(
    dest: schemas.DestinationCreateSchema, 
    db: Session = Depends(get_db),
    _ = Depends(require_admin)
):
    return crud.create_destination(db, dest)

@app.post("/api/v1/catalogue/upload", status_code=status.HTTP_200_OK)
def upload_images(
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
    _ = Depends(require_admin)
):
    urls = upload_images_to_cloudinary(files)
    return {"image_urls": urls}


@app.get("/api/v1/catalogue/trips", response_model=List[schemas.TripResponseSchema])
def get_trips(
    destination_slug: Optional[str] = None,
    difficulty: Optional[str] = None,
    max_duration: Optional[int] = None,
    db: Session = Depends(get_db)
):
    return crud.get_trips(db, destination_slug, difficulty, max_duration)

@app.get("/api/v1/catalogue/trips/{slug}", response_model=schemas.TripResponseSchema)
def get_trip(slug: str, db: Session = Depends(get_db)):
    trip = crud.get_trip_by_slug(db, slug)
    if not trip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trip not found")
    return trip

@app.post("/api/v1/catalogue/trips", response_model=schemas.TripResponseSchema, status_code=status.HTTP_201_CREATED)
def create_trip(
    trip: schemas.TripCreateSchema,
    db: Session = Depends(get_db),
    _ = Depends(require_admin)
):
    db_trip = crud.get_trip_by_slug(db, trip.slug)
    if db_trip:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Slug already exists")
    dest = db.query(models.Destination).filter(models.Destination.id == trip.destination_id).first()
    if not dest:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Destination not found")
    return crud.create_trip(db, trip)

@app.post("/api/v1/catalogue/departures", response_model=schemas.DepartureResponseSchema, status_code=status.HTTP_201_CREATED)
def create_departure(
    dep: schemas.DepartureCreateSchema,
    db: Session = Depends(get_db),
    _ = Depends(require_admin)
):
    trip = crud.get_trip(db, dep.trip_id)
    if not trip:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Trip not found")
    return crud.create_departure(db, dep)

@app.get("/api/v1/catalogue/departures/{id}/availability", response_model=schemas.AvailabilityResponseSchema)
def get_departure_availability(id: uuid.UUID, db: Session = Depends(get_db)):
    dep = crud.get_departure(db, id)
    if not dep:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Departure not found")
    return {
        "departure_id": dep.id,
        "max_slots": dep.max_slots,
        "booked_slots": dep.booked_slots,
        "remaining_slots": dep.max_slots - dep.booked_slots
    }

# Private internal endpoint used by Booking service to reserve/release slots
@app.put("/api/v1/catalogue/departures/{id}/update-slots")
def update_slots(id: uuid.UUID, slots_count: int, db: Session = Depends(get_db)):
    dep = crud.get_departure(db, id)
    if not dep:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Departure not found")
    if dep.booked_slots + slots_count > dep.max_slots:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Not enough slots available")
    if dep.booked_slots + slots_count < 0:
         raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid slot modification request")
         
    crud.update_departure_slots(db, id, slots_count)
    return {"detail": "Slots updated successfully", "booked_slots": dep.booked_slots}

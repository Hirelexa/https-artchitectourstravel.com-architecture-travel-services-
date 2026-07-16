from dotenv import load_dotenv
load_dotenv()
from typing import Optional
from fastapi import FastAPI, Depends, HTTPException, Header, status
from sqlalchemy.orm import Session
from backend.database import init_db, get_db, SessionLocal
from . import schemas, crud

app = FastAPI(title="Trip Service", version="1.0.0")


@app.on_event("startup")
def startup_event():
    init_db()
    db = SessionLocal()
    try:
        if not crud.get_trips(db):
            crud.create_trip(db, schemas.TripCreateSchema(
                slug="china",
                destination="China",
                country="China",
                region="asia",
                image="https://example.com/trip-china.jpg",
                month="October",
                dates="10 - 23 October 2026",
                price="€ 4.750",
                status="Open",
                duration="14 days",
                map=schemas.TripMapSchema(x=74, y=37),
                intro="A 14-day architectural journey through China's most striking landmarks.",
                participants="20 min",
                highlightsTag="OMA · Zaha Hadid · Herzog & de Meuron",
                program=[
                    schemas.TripProgramDaySchema(
                        date="Oct 10",
                        title="Arrival in Beijing",
                        body="Arrival at Beijing Airport and transfer to hotel.",
                    ),
                ],
                highlights=["Private access to landmark buildings"],
                hotels=["Beijing · 3 nights"],
                bookingConditions=["Booking deposit: € 550"],
                cancellation=["More than 90 days before departure: full refund"],
                included=["13 nights in a double room with breakfast"],
                notIncluded=["International flights"],
                addons=["Single-room supplement · € 990"],
            ))
    finally:
        db.close()


def require_admin(x_user_roles: Optional[str] = Header(None)):
    if not x_user_roles or "admin" not in x_user_roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin authorization required")


@app.get("/api/v1/trip/trips")
def list_trips(
    region: Optional[str] = None,
    status: Optional[str] = None,
    exclude: Optional[str] = None,
    limit: Optional[int] = None,
    db: Session = Depends(get_db),
):
    trips = crud.get_trips(db, region=region, status=status, exclude=exclude, limit=limit)
    total = crud.count_trips(db, region=region, status=status)
    return {
        "data": [crud.serialize_trip_summary(t) for t in trips],
        "meta": {"total": total, "page": 1, "limit": limit or total},
    }


@app.get("/api/v1/trip/trips/{slug}")
def get_trip(slug: str, db: Session = Depends(get_db)):
    trip = crud.get_trip_by_slug(db, slug)
    if not trip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trip not found")
    return crud.serialize_trip_detail(trip)


@app.post("/api/v1/trip/trips", response_model=schemas.TripSummaryResponseSchema, status_code=status.HTTP_201_CREATED)
def create_trip(
    trip_in: schemas.TripCreateSchema,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    existing = crud.get_trip_by_slug(db, trip_in.slug)
    if existing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Slug already exists")
    trip = crud.create_trip(db, trip_in)
    return crud.serialize_trip_summary(trip)


@app.post("/api/v1/trip/bookings", response_model=schemas.BookingResponseSchema, status_code=status.HTTP_201_CREATED)
def create_booking(booking_in: schemas.BookingCreateSchema, db: Session = Depends(get_db)):
    trip = crud.get_trip_by_slug(db, booking_in.tripSlug)
    if not trip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trip not found")
    booking = crud.create_booking(db, trip, booking_in)
    return {
        "id": f"bkg_{booking.id.hex[:10]}",
        "status": "received",
        "message": "Booking request received.",
    }


@app.post("/api/v1/trip/inquiries", response_model=schemas.InquiryResponseSchema, status_code=status.HTTP_201_CREATED)
def create_inquiry(inquiry_in: schemas.InquiryCreateSchema, db: Session = Depends(get_db)):
    inquiry = crud.create_inquiry(db, inquiry_in)
    return {"id": f"inq_{inquiry.id.hex[:10]}", "status": "received"}


@app.post("/api/v1/trip/newsletter", response_model=schemas.NewsletterResponseSchema, status_code=status.HTTP_201_CREATED)
def subscribe_newsletter(newsletter_in: schemas.NewsletterCreateSchema, db: Session = Depends(get_db)):
    crud.create_newsletter_subscription(db, newsletter_in.email)
    return {"status": "subscribed"}

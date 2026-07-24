from dotenv import load_dotenv
load_dotenv()
import logging
import os
logging.basicConfig(level=logging.INFO)
from typing import List, Optional
from fastapi import BackgroundTasks, FastAPI, Depends, HTTPException, Header, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from backend.database import init_db, get_db, SessionLocal
from . import schemas, crud, wetravel
from .email_service import send_welcome_email

logger = logging.getLogger(__name__)
logger.info(
    "SMTP config at startup: host=%r user=%r pass_set=%s",
    os.getenv("SMTP_HOST"), os.getenv("SMTP_USER"), bool(os.getenv("SMTP_PASS")),
)

app = FastAPI(title="Trip Service", version="1.0.0")

# Allows the frontend dev server (different origin/port) to call this API directly
# when testing trip-service standalone, outside the gateway's own auth/CORS layer.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup_event():
    init_db()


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
    
    # 1. Attempt to create draft trip on WeTravel
    trip_data_for_wetravel = {
        "title": trip_in.destination,
        "start_date": trip_in.dates.split(" ")[0] if trip_in.dates else "2025-01-01"
    }
    wetravel_uuid = wetravel.create_draft_trip(trip_data_for_wetravel)

    # 2. Create the local trip with the (optional) wetravel_uuid
    trip = crud.create_trip(db, trip_in, wetravel_uuid=wetravel_uuid)
    return crud.serialize_trip_summary(trip)


@app.patch("/api/v1/trip/trips/{slug}")
def update_trip(
    slug: str,
    trip_in: schemas.TripUpdateSchema,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    trip = crud.get_trip_by_slug(db, slug)
    if not trip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trip not found")
    trip = crud.update_trip(db, trip, trip_in)
    return crud.serialize_trip_detail(trip)


@app.delete("/api/v1/trip/trips/{slug}", status_code=status.HTTP_204_NO_CONTENT)
def delete_trip(
    slug: str,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    trip = crud.get_trip_by_slug(db, slug)
    if not trip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trip not found")
    crud.delete_trip(db, trip)
    return None


@app.get("/api/v1/trip/bookings", response_model=List[schemas.BookingListItemSchema])
def list_bookings(db: Session = Depends(get_db), _=Depends(require_admin)):
    return [crud.serialize_booking(b) for b in crud.get_bookings(db)]


@app.get("/api/v1/trip/inquiries", response_model=List[schemas.InquiryListItemSchema])
def list_inquiries(db: Session = Depends(get_db), _=Depends(require_admin)):
    return [crud.serialize_inquiry(i) for i in crud.get_inquiries(db)]


@app.get("/api/v1/trip/newsletter", response_model=List[schemas.NewsletterListItemSchema])
def list_newsletter_subscriptions(db: Session = Depends(get_db), _=Depends(require_admin)):
    return [crud.serialize_newsletter_subscription(s) for s in crud.get_newsletter_subscriptions(db)]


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
    
    # 1. Opt-in to newsletter if checked
    if inquiry_in.subscribeNewsletter:
        try:
            crud.create_newsletter_subscription(db, inquiry_in.email)
        except Exception as newsletter_err:
            print("Newsletter subscription from inquiry opt-in failed:", newsletter_err)
            
    # 2. CRM Lead Integration: upsert into we_travel.contacts
    try:
        from sqlalchemy import text
        res = db.execute(
            text("SELECT id, status FROM we_travel.contacts WHERE email = :email"),
            {"email": inquiry_in.email}
        ).fetchone()
        
        if res:
            if res[1] != 'CUSTOMER':
                db.execute(
                    text("UPDATE we_travel.contacts SET status = 'LEAD', first_name = :first_name, last_name = :last_name, phone = :phone WHERE id = :id"),
                    {
                        "id": res[0],
                        "first_name": inquiry_in.firstName,
                        "last_name": inquiry_in.lastName,
                        "phone": inquiry_in.phone
                    }
                )
        else:
            import uuid
            contact_id = str(uuid.uuid4())
            db.execute(
                text("""
                    INSERT INTO we_travel.contacts (id, first_name, last_name, email, phone, status, source)
                    VALUES (:id, :first_name, :last_name, :email, :phone, 'LEAD', 'Trips Portal Inquiry')
                """),
                {
                    "id": contact_id,
                    "first_name": inquiry_in.firstName,
                    "last_name": inquiry_in.lastName,
                    "email": inquiry_in.email,
                    "phone": inquiry_in.phone
                }
            )
        db.commit()
    except Exception as crm_err:
        print("CRM Lead integration failed in trip-service:", crm_err)
        
    return {"id": f"inq_{inquiry.id.hex[:10]}", "status": inquiry.status}


@app.put("/api/v1/trip/inquiries/{inquiry_id}", response_model=schemas.InquiryListItemSchema)
def update_inquiry_status(
    inquiry_id: str,
    data: schemas.InquiryStatusUpdateSchema,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    inquiry = crud.get_inquiry_by_id(db, inquiry_id)
    if not inquiry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inquiry not found")
    inquiry = crud.update_inquiry_status(db, inquiry, data.status)
    return crud.serialize_inquiry(inquiry)


@app.delete("/api/v1/trip/inquiries/{inquiry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_inquiry(
    inquiry_id: str,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    inquiry = crud.get_inquiry_by_id(db, inquiry_id)
    if not inquiry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inquiry not found")
    crud.delete_inquiry(db, inquiry)
    return None


@app.post("/api/v1/trip/newsletter", response_model=schemas.NewsletterResponseSchema, status_code=status.HTTP_201_CREATED)
def subscribe_newsletter(
    newsletter_in: schemas.NewsletterCreateSchema,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    _, created = crud.create_newsletter_subscription(db, newsletter_in.email)
    if created:
        # Sent in the background so the request doesn't wait on outbound SMTP;
        # failures are logged inside send_welcome_email and never surface here.
        background_tasks.add_task(send_welcome_email, newsletter_in.email)
    return {"status": "subscribed"}

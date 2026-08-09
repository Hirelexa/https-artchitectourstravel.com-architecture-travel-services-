import os
from dotenv import load_dotenv

# Try loading from central backend root first
central_env = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), ".env")
if os.path.exists(central_env):
    load_dotenv(central_env)
else:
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
from .email_service import send_welcome_email, send_inquiry_confirmation_email
from .realtime import models as realtime_models  # noqa: F401 - registers webhook_outbox/webhook_inbox on Base
from .realtime.publisher import enqueue_and_broadcast
from .realtime.receiver import router as webhooks_router
from .realtime.stream import router as realtime_stream_router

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


app.include_router(webhooks_router, tags=["Webhooks"])
app.include_router(realtime_stream_router, tags=["Realtime"])


@app.on_event("startup")
def startup_event():
    init_db()


def require_admin(x_user_roles: Optional[str] = Header(None)):
    if not x_user_roles or "admin" not in x_user_roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin authorization required")


def require_customer_login(authorization: Optional[str] = Header(None)) -> dict:
    """Trip Registration/booking requires a logged-in customer. Verifies the
    same JWT auth-service issues on /auth/login (its own security.py signs
    with JWT_SECRET/JWT_ALGORITHM env vars, HS256, payload {sub, email, roles,
    type: "access"}) — decoded independently here rather than imported, since
    services in this repo don't import each other's Python modules (they only
    share the Postgres instance), just as the raw-SQL brevo.contacts upserts
    a few lines below do the same thing for a different service's tables."""
    import jwt as pyjwt
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Login required to register for a trip")
    token = authorization.split(" ", 1)[1].strip()
    secret = os.getenv("JWT_SECRET", "super-secret-travel-os-jwt-signing-key-2026")
    algorithm = os.getenv("JWT_ALGORITHM", "HS256")
    try:
        payload = pyjwt.decode(token, secret, algorithms=[algorithm])
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session")
    if payload.get("type") != "access" or not payload.get("sub"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session")
    return payload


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
def list_inquiries(contact_id: Optional[str] = None, db: Session = Depends(get_db), _=Depends(require_admin)):
    return [crud.serialize_inquiry(i) for i in crud.get_inquiries(db, contact_id=contact_id)]


@app.get("/api/v1/trip/newsletter", response_model=List[schemas.NewsletterListItemSchema])
def list_newsletter_subscriptions(db: Session = Depends(get_db), _=Depends(require_admin)):
    return [crud.serialize_newsletter_subscription(s) for s in crud.get_newsletter_subscriptions(db)]


@app.post("/api/v1/trip/bookings", response_model=schemas.BookingResponseSchema, status_code=status.HTTP_201_CREATED)
def create_booking(
    booking_in: schemas.BookingCreateSchema,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_customer_login),
):
    trip = crud.get_trip_by_slug(db, booking_in.tripSlug)
    if not trip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trip not found")
    booking = crud.create_booking(db, trip, booking_in)
    enqueue_and_broadcast(db, "booking.created", {
        "id": str(booking.id), "trip_id": str(booking.trip_id),
        "full_name": booking.full_name, "email": booking.email, "travelers": booking.travelers,
    })
    return {
        "id": f"bkg_{booking.id.hex[:10]}",
        "status": "received",
        "message": "Booking request received.",
    }


@app.post("/api/v1/trip/inquiries", response_model=schemas.InquiryResponseSchema, status_code=status.HTTP_201_CREATED)
def create_inquiry(inquiry_in: schemas.InquiryCreateSchema, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    inquiry = crud.create_inquiry(db, inquiry_in)

    # Dispatch confirmation email in the background (tours_service's inquiry
    # endpoint already does this — trip-service's never did).
    background_tasks.add_task(
        send_inquiry_confirmation_email, inquiry_in.email, inquiry_in.firstName, inquiry_in.message
    )

    # Notify we_travel_service (webhook) and this service's own admin UI (local SSE
    # broadcast) that a new "Get in Touch" submission arrived. we_travel_service's
    # handler is a no-op on the data side — the CRM/Brevo upsert a few lines below
    # already writes directly into we_travel.contacts/brevo.contacts since all
    # three services share this Postgres instance — it exists purely to drive the
    # live update in the WeTravel admin's contacts list.
    enqueue_and_broadcast(db, "contact.created", {
        "first_name": inquiry_in.firstName, "last_name": inquiry_in.lastName,
        "email": inquiry_in.email, "phone": inquiry_in.phone, "source": "Trips Portal Inquiry",
    }, targets={"we_travel"})

    # 1. Opt-in to newsletter if checked
    if inquiry_in.subscribeNewsletter:
        try:
            _, created = crud.create_newsletter_subscription(db, inquiry_in.email)
            if created:
                background_tasks.add_task(send_welcome_email, inquiry_in.email, inquiry_in.firstName)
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

        # ── Brevo Contacts Integration ──
        import json
        res_brevo = db.execute(
            text("SELECT id FROM brevo.contacts WHERE email = :email"),
            {"email": inquiry_in.email}
        ).fetchone()

        status_str = "subscribed" if inquiry_in.subscribeNewsletter else "unsubscribed"
        alta_str = "Quiero recibir e..." if inquiry_in.subscribeNewsletter else "No quiero recib..."

        brevo_attrs = {
            "description": inquiry_in.message,
            "alta_en_lista": alta_str,
            "tipo_de_cliente": "Viajes",
            "bd_newsletter": "General Updates",
            "idioma": inquiry_in.language or "English",
            "city": inquiry_in.destination or ""
        }

        if res_brevo:
            db.execute(
                text("""
                    UPDATE brevo.contacts 
                    SET first_name = :first_name, last_name = :last_name, phone = :phone, status = :status, attributes = :attributes, updated_at = NOW()
                    WHERE id = :id
                """),
                {
                    "id": res_brevo[0],
                    "first_name": inquiry_in.firstName,
                    "last_name": inquiry_in.lastName,
                    "phone": inquiry_in.phone,
                    "status": status_str,
                    "attributes": json.dumps(brevo_attrs)
                }
            )
        else:
            import uuid
            brevo_id = str(uuid.uuid4())
            db.execute(
                text("""
                    INSERT INTO brevo.contacts (id, email, first_name, last_name, phone, status, attributes, created_at, updated_at)
                    VALUES (:id, :email, :first_name, :last_name, :phone, :status, :attributes, NOW(), NOW())
                """),
                {
                    "id": brevo_id,
                    "email": inquiry_in.email,
                    "first_name": inquiry_in.firstName,
                    "last_name": inquiry_in.lastName,
                    "phone": inquiry_in.phone,
                    "status": status_str,
                    "attributes": json.dumps(brevo_attrs)
                }
            )

        # ── Auto-Subscribe to Lists mapping inquiry types ──
        inq_type_input = (inquiry_in.inquiryType or "").lower()
        inquiry_type_str = "Tour Package Inquiry"
        if "workshops" in inq_type_input:
            inquiry_type_str = "Architecture Workshops"
        elif "talk" in inq_type_input:
            inquiry_type_str = "Architecture Talks"
        elif "tailor" in inq_type_input or "collaboration" in inq_type_input:
            inquiry_type_str = "Tailor-made Tours"
        elif "newsletter" in inq_type_input:
            inquiry_type_str = "Newsletter Subscription"
        elif "booking" in inq_type_input:
            inquiry_type_str = "Tour Bookings"

        contact_id_to_member = res_brevo[0] if res_brevo else brevo_id

        lists_matching = db.execute(
            text("SELECT id, inquiry_types FROM brevo.contact_lists")
        ).fetchall()

        for list_id, inquiry_types_json in lists_matching:
            inq_list = []
            if isinstance(inquiry_types_json, str):
                try:
                    inq_list = json.loads(inquiry_types_json)
                except:
                    pass
            elif isinstance(inquiry_types_json, list):
                inq_list = inquiry_types_json

            if inquiry_type_str in inq_list:
                mem_exists = db.execute(
                    text("SELECT id FROM brevo.contact_list_memberships WHERE contact_id = :contact_id AND list_id = :list_id"),
                    {"contact_id": contact_id_to_member, "list_id": list_id}
                ).fetchone()

                if not mem_exists:
                    import uuid
                    mem_id = str(uuid.uuid4())
                    db.execute(
                        text("INSERT INTO brevo.contact_list_memberships (id, contact_id, list_id, added_at) VALUES (:id, :contact_id, :list_id, NOW())"),
                        {"id": mem_id, "contact_id": contact_id_to_member, "list_id": list_id}
                    )

        # Persist the link so a Contact's admin view can show inquiries from them.
        inquiry.brevo_contact_id = contact_id_to_member
        db.add(inquiry)
        db.commit()
    except Exception as crm_err:
        print("CRM Lead integration failed in trip-service:", crm_err)
        
    return {"id": f"inq_{inquiry.id.hex[:10]}", "status": inquiry.status}


@app.put("/api/v1/trip/inquiries/{inquiry_id}", response_model=schemas.InquiryListItemSchema)
def update_inquiry(
    inquiry_id: str,
    data: schemas.InquiryUpdateSchema,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    inquiry = crud.get_inquiry_by_id(db, inquiry_id)
    if not inquiry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inquiry not found")
    inquiry = crud.update_inquiry(db, inquiry, data)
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

    # ── Brevo Contacts Integration ── standalone newsletter signups (not tied
    # to an inquiry form) previously never touched brevo.contacts — mirrors the
    # same upsert the inquiry flows already do, so every subscriber becomes a
    # Brevo contact regardless of which form they came through.
    try:
        from sqlalchemy import text
        import json
        res_brevo = db.execute(
            text("SELECT id, attributes FROM brevo.contacts WHERE email = :email"),
            {"email": newsletter_in.email}
        ).fetchone()
        if res_brevo:
            attrs = dict(res_brevo[1] or {})
            attrs["bd_newsletter"] = "General Updates"
            db.execute(
                text("UPDATE brevo.contacts SET status = 'subscribed', attributes = :attributes, updated_at = NOW() WHERE id = :id"),
                {"id": res_brevo[0], "attributes": json.dumps(attrs)}
            )
        else:
            import uuid
            db.execute(
                text("""
                    INSERT INTO brevo.contacts (id, email, status, attributes, created_at, updated_at)
                    VALUES (:id, :email, 'subscribed', :attributes, NOW(), NOW())
                """),
                {"id": str(uuid.uuid4()), "email": newsletter_in.email, "attributes": json.dumps({"bd_newsletter": "General Updates"})}
            )
        db.commit()
    except Exception as crm_err:
        print("Brevo contact sync failed for newsletter subscribe:", crm_err)

    if created:
        # Sent in the background so the request doesn't wait on outbound SMTP;
        # failures are logged inside send_welcome_email and never surface here.
        background_tasks.add_task(send_welcome_email, newsletter_in.email)
    return {"status": "subscribed"}


@app.get("/api/v1/trip/site-stats", response_model=schemas.SiteStatsResponseSchema)
def get_trip_site_stats(db: Session = Depends(get_db)):
    return crud.get_site_stats(db)


@app.put("/api/v1/trip/site-stats", response_model=schemas.SiteStatsResponseSchema)
def update_trip_site_stats(data: schemas.SiteStatsUpdateSchema, db: Session = Depends(get_db)):
    result = crud.update_site_stats(db, data)
    enqueue_and_broadcast(db, "stats.updated", {"source": "trip"})
    return result

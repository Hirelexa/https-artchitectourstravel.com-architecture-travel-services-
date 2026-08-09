import os
import secrets
from datetime import datetime, timedelta

import io

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import models
from ...config import settings
from ...crud import TourCRUD, BookingCRUD, PaymentCRUD, InvoiceCRUD
from ...services import PaymentService, PDFService
from ...utils.security import hash_password

router = APIRouter()


def require_customer_login(authorization: str | None = Header(None)) -> dict:
    """Trip Registration/booking requires a logged-in customer. Verifies the
    JWT auth-service issues on /api/v1/auth/token (its security.py signs with
    JWT_SECRET/JWT_ALGORITHM env vars, HS256, payload {sub, email, roles,
    type: "access"}). Decoded independently here (not imported) since services
    in this repo don't import each other's Python modules — mirrors
    trip-service's identical require_customer_login in app/main.py, which
    gates its own separate (currently unused-by-the-storefront) bookings
    endpoint the same way."""
    import jwt as pyjwt
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Login required to register for a trip")
    token = authorization.split(" ", 1)[1].strip()
    secret = os.getenv("JWT_SECRET", "super-secret-travel-os-jwt-signing-key-2026")
    algorithm = os.getenv("JWT_ALGORITHM", "HS256")
    try:
        payload = pyjwt.decode(token, secret, algorithms=[algorithm])
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    if payload.get("type") != "access" or not payload.get("sub"):
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return payload

# Fallback price used only when a trip has no packages configured yet —
# keeps the public booking flow usable while pricing is being set up.
_FALLBACK_PRICE_PER_TRAVELER = 0.0


class PublicBookingCreate(BaseModel):
    tripSlug: str
    name: str
    email: EmailStr
    phone: str
    travelers: int = Field(..., gt=0)
    paymentMethod: str
    paymentToken: str | None = None
    # Selected from the trip page's date picker (PublicTourDeparture.tourId / .date).
    # Either can identify the exact departure; when neither matches, we fall back to
    # "first available with capacity" (or auto-create one) so booking never hard-fails.
    tourId: str | None = None
    departureDate: str | None = None  # ISO date, e.g. "2026-11-05"
    customAnswers: dict | None = None


class PublicBookingResponse(BaseModel):
    id: str
    status: str
    message: str
    clientSecret: str | None = None
    paymentIntentId: str | None = None


class PublicPaymentConfirm(BaseModel):
    paymentIntentId: str


def _get_or_create_tour(db: Session, trip: models.Trip, travelers: int, tour_id: str | None, departure_date: str | None) -> models.Tour:
    if tour_id:
        for tour in trip.tours:
            if tour.id == tour_id:
                return tour
    if departure_date:
        for tour in trip.tours:
            if tour.departure_date and tour.departure_date.date().isoformat() == departure_date:
                return tour

    for tour in trip.tours:
        if tour.status == "scheduled" and (tour.available_slots - tour.booked_slots) >= travelers:
            return tour

    departure = trip.start_date or (datetime.utcnow() + timedelta(days=30))
    ret = trip.end_date or (departure + timedelta(days=trip.duration_days or 7))
    return TourCRUD.create(db, {
        "trip_id": trip.id,
        "departure_date": departure,
        "return_date": ret,
        "status": "scheduled",
        "available_slots": trip.max_pax or 20,
        "booked_slots": 0,
    })


def _get_or_create_guest(db: Session, name: str, email: str) -> models.User:
    user = db.query(models.User).filter(models.User.email == email).first()
    if user:
        return user
    user = models.User(
        email=email,
        hashed_password=hash_password(secrets.token_urlsafe(24)),
        full_name=name,
        role=models.UserRole.CUSTOMER,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _price_per_traveler(trip: models.Trip) -> float:
    prices = [p.price for p in trip.packages if p.price is not None]
    return min(prices) if prices else _FALLBACK_PRICE_PER_TRAVELER


@router.post("", response_model=PublicBookingResponse, status_code=201)
def create_public_booking(
    data: PublicBookingCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_customer_login),
):
    trip = db.query(models.Trip).filter(models.Trip.slug == data.tripSlug).first()
    if not trip or trip.status == models.TripStatus.DRAFT:
        raise HTTPException(status_code=404, detail="Trip not found")

    tour = _get_or_create_tour(db, trip, data.travelers, data.tourId, data.departureDate)
    if (tour.available_slots - tour.booked_slots) < data.travelers:
        raise HTTPException(status_code=400, detail="Not enough slots available for this departure")

    guest = _get_or_create_guest(db, data.name, data.email)
    total_price = round(_price_per_traveler(trip) * data.travelers, 2)

    booking_notes = f"Public site booking · {data.phone} · {data.travelers} traveler(s)"
    if data.customAnswers:
        answers_str = "\n".join(f"- {k}: {v}" for k, v in data.customAnswers.items() if v)
        if answers_str:
            booking_notes += f"\n\nCustom Answers:\n{answers_str}"

    booking = BookingCRUD.create(db, {
        "tour_id": tour.id,
        "customer_id": guest.id,
        "total_price": total_price,
        "deposit_paid": 0.0,
        "balance_due": total_price,
        "notes": booking_notes,
    })

    payment = PaymentCRUD.create(db, {
        "booking_id": booking.id,
        "amount": total_price,
        "currency": "EUR",
        "method": data.paymentMethod,
        "status": "pending",
        "provider_ref": data.paymentToken,
        "customer_name": data.name,
        "customer_email": data.email,
    })

    InvoiceCRUD.create(db, booking.id, number=f"INV-{booking.id[:8].upper()}")

    client_secret = None
    payment_intent_id = None
    if data.paymentMethod == "card" and settings.STRIPE_SECRET_KEY and total_price > 0:
        try:
            from ...integrations.stripe import StripeClient
            result = StripeClient.create_payment_intent(
                amount_cents=int(round(total_price * 100)),
                currency="eur",
                metadata={"booking_id": booking.id, "trip_slug": trip.slug},
                receipt_email=data.email,
            )
            client_secret = result["client_secret"]
            payment_intent_id = result["payment_intent_id"]
            payment.stripe_payment_intent_id = payment_intent_id
            payment.provider_ref = payment_intent_id
            db.commit()
        except Exception as stripe_err:
            # Booking is still recorded as pending so it isn't lost — the card
            # payment can be retried or collected manually from the CRM.
            print("Stripe PaymentIntent creation failed:", stripe_err)

    tour.booked_slots += data.travelers

    # ── CRM Contact Integration ──
    # Upsert the customer in we_travel.contacts as a CUSTOMER
    try:
        # Split name into first and last
        name_parts = data.name.strip().split(None, 1)
        first_name = name_parts[0] if name_parts else "Guest"
        last_name = name_parts[1] if len(name_parts) > 1 else ""
        
        # Check if contact exists
        contact = db.query(models.Contact).filter(models.Contact.email == data.email).first()
        if contact:
            # Update status to CUSTOMER (since booking is completed!)
            contact.status = models.ContactStatus.CUSTOMER
            contact.first_name = first_name
            contact.last_name = last_name
            contact.phone = data.phone
        else:
            import uuid
            new_contact = models.Contact(
                id=str(uuid.uuid4()),
                first_name=first_name,
                last_name=last_name,
                email=data.email,
                phone=data.phone,
                status=models.ContactStatus.CUSTOMER,
                source="Website Booking"
            )
            db.add(new_contact)
    except Exception as contact_err:
        print("CRM Contact Integration Error (Booking):", contact_err)

    db.commit()

    return {
        "id": booking.id,
        "status": "received",
        "message": "Booking request received.",
        "clientSecret": client_secret,
        "paymentIntentId": payment_intent_id,
    }


@router.post("/confirm-payment")
def confirm_public_booking_payment(data: PublicPaymentConfirm, db: Session = Depends(get_db)):
    return PaymentService.confirm_payment_intent(db, data.paymentIntentId)


@router.get("/{booking_id}/invoice.pdf")
def download_public_invoice(booking_id: str, db: Session = Depends(get_db)):
    # Unauthenticated by design — the invoice-email "View invoice" link is opened by a
    # guest-checkout customer who has no portal session. booking_id is an unguessable
    # UUID, matching the trust model the rest of this public router already relies on.
    pdf_bytes = PDFService.generate_invoice_pdf(db, booking_id)
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f"inline; filename=invoice-{booking_id[:8]}.pdf"},
    )

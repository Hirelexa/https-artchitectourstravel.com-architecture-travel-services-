import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Optional, List
from sqlalchemy.orm import Session
from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError
from fastapi import HTTPException, status
import re
import secrets
import os

from . import models, schemas
from .crud import (
    UserCRUD, SessionCRUD, ContactCRUD, OpportunityCRUD, NoteCRUD,
    CRMTaskCRUD, ActivityLogCRUD, TripCRUD, TourCRUD, BookingCRUD,
    PaymentCRUD, DiscountCRUD, InvoiceCRUD, GuideCRUD, SupplierCRUD,
    AIConversationCRUD, KnowledgeDocCRUD, RefundCRUD, PasswordResetCRUD,
    DestinationCRUD, _is_public_trip, _parse_trip_metadata,
    _trip_description, _trip_dates, _trip_price,
)
from .realtime.publisher import enqueue_and_broadcast
from .utils.security import (
    hash_password, verify_password, create_access_token, create_refresh_token, decode_token,
)
from .config import settings
from .db_config import SessionLocal

logger = logging.getLogger(__name__)


# ════════════════════════════════════════
#  AUTH SERVICE
# ════════════════════════════════════════
class AuthService:
    @staticmethod
    def register(db: Session, data: schemas.UserRegister) -> models.User:
        if UserCRUD.get_by_email(db, data.email):
            raise HTTPException(status_code=400, detail="Email already registered")
        user = UserCRUD.create(
            db,
            email=data.email,
            hashed_password=hash_password(data.password),
            role=models.UserRole.CUSTOMER,
            full_name=data.full_name,
        )
        try:
            EmailService.send_welcome_email(db, user.id)
        except Exception:
            logger.exception("Failed to send welcome email to %s", user.email)
        return user

    @staticmethod
    def login(db: Session, data: schemas.UserLogin) -> dict:
        user = UserCRUD.get_by_email(db, data.email)
        if not user or not verify_password(data.password, user.hashed_password):
            raise HTTPException(status_code=401, detail="Invalid credentials")
        if not user.is_active:
            raise HTTPException(status_code=403, detail="Account inactive")
        access_token = create_access_token({"sub": user.id, "role": user.role})
        refresh_token = create_refresh_token({"sub": user.id})
        expires_at = datetime.utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
        SessionCRUD.create(db, user_id=user.id, refresh_token=refresh_token, expires_at=expires_at)
        return {"access_token": access_token, "refresh_token": refresh_token, "token_type": "bearer"}

    @staticmethod
    def refresh_token(db: Session, refresh_token: str) -> dict:
        payload = decode_token(refresh_token)
        if not payload or payload.get("type") != "refresh":
            raise HTTPException(status_code=401, detail="Invalid refresh token")
        session = SessionCRUD.get_by_token(db, refresh_token)
        if not session:
            raise HTTPException(status_code=401, detail="Refresh token not found")
        expires = session.expires_at
        if expires.tzinfo is not None:
            from datetime import timezone
            expires = expires.replace(tzinfo=None)
        if expires < datetime.utcnow():
            raise HTTPException(status_code=401, detail="Refresh token expired")
        user = UserCRUD.get_by_id(db, payload.get("sub"))
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        SessionCRUD.delete(db, refresh_token)
        access_token = create_access_token({"sub": user.id, "role": user.role})
        new_refresh = create_refresh_token({"sub": user.id})
        expires_at = datetime.utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
        SessionCRUD.create(db, user_id=user.id, refresh_token=new_refresh, expires_at=expires_at)
        return {"access_token": access_token, "refresh_token": new_refresh, "token_type": "bearer"}


# ════════════════════════════════════════
#  CRM SERVICE
# ════════════════════════════════════════
class CRMService:
    @staticmethod
    def create_contact(db: Session, data: schemas.ContactCreate) -> models.Contact:
        contact = ContactCRUD.create(db, data)
        ActivityLogCRUD.create(
            db, contact.id, "contact_created",
            f"Contact {data.first_name} {data.last_name} created"
        )
        return contact

    @staticmethod
    def convert_lead(db: Session, contact_id: str) -> models.Contact:
        contact = ContactCRUD.get_by_id(db, contact_id)
        if not contact:
            raise HTTPException(status_code=404, detail="Contact not found")
        contact = ContactCRUD.update(db, contact, {"status": models.ContactStatus.CUSTOMER})
        ActivityLogCRUD.create(db, contact_id, "lead_converted", "Converted from lead to customer")
        return contact

    @staticmethod
    def add_note(
        db: Session, contact_id: str, body: str, created_by: str, opportunity_id: Optional[str] = None
    ) -> models.Note:
        if not ContactCRUD.get_by_id(db, contact_id):
            raise HTTPException(status_code=404, detail="Contact not found")
        if not (body or "").strip():
            raise HTTPException(status_code=400, detail="The note is empty")
        from .crm_links import log_activity, touch_contact_opportunities
        note = NoteCRUD.create(db, contact_id=contact_id, body=body.strip(), created_by=created_by)
        if opportunity_id:
            note.opportunity_id = opportunity_id
        touch_contact_opportunities(db, contact_id, only=opportunity_id)
        log_activity(db, contact_id, "note_added", "Note added", opportunity_id=opportunity_id, user_id=created_by)
        db.refresh(note)
        return note

    @staticmethod
    def add_task(
        db: Session, contact_id: str, data: schemas.CRMTaskCreate, created_by: Optional[str] = None
    ) -> models.CRMTask:
        if not ContactCRUD.get_by_id(db, contact_id):
            raise HTTPException(status_code=404, detail="Contact not found")
        from .crm_links import log_activity, validate_staff_user
        try:
            validate_staff_user(db, data.assigned_to)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        if not (data.title or "").strip():
            raise HTTPException(status_code=400, detail="Enter a task title")
        task_data = data.model_dump()
        task_data["title"] = data.title.strip()
        task_data["assigned_to"] = data.assigned_to or None
        task_data["created_by"] = created_by
        task = CRMTaskCRUD.create(db, contact_id, task_data)
        log_activity(db, contact_id, "task_added", f"Task added: {task.title}",
                     opportunity_id=task.opportunity_id, user_id=created_by)
        db.refresh(task)
        return task


# ════════════════════════════════════════
#  TRIP SERVICE
# ════════════════════════════════════════
def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return slug or "trip"


class TripService:
    @staticmethod
    def create_trip(db: Session, data: schemas.TripCreate) -> models.Trip:
        if not data.slug:
            data = data.model_copy(update={"slug": TripService._unique_slug(db, _slugify(data.title))})
        else:
            data = data.model_copy(update={"slug": TripService._unique_slug(db, _slugify(data.slug))})
        link = TripService._tour_city_link(db, data.trip_metadata, data.destination, data.destination_id)
        if link:
            data = data.model_copy(update=link)
        trip = TripCRUD.create(db, data)
        # A trip now lives at /trips/{slug}: an old redirect from that path would
        # hide it (client feedback 05/12 C4). Never breaks the create.
        if trip.slug and not TripService._is_tour_metadata(trip.trip_metadata):
            from . import url_redirects
            url_redirects.safe_drop_redirect(db, url_redirects.trip_path(trip.slug))
        TripService._sync_departure_from_dates(db, trip)
        return trip

    @staticmethod
    def _is_tour_metadata(raw) -> bool:
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except (ValueError, TypeError):
                return False
        return isinstance(raw, dict) and str(raw.get("tripType") or "").strip().lower() == "tour"

    @staticmethod
    def _tour_city_link(db: Session, raw_meta, destination: Optional[str], destination_id: Optional[str]) -> Optional[dict]:
        """Country → City → Tour (client feedback 23/11 §8.3).

        A tour (trip_metadata.tripType == "tour") must be linked to a Tours
        city record. When a client saves one without ``destination_id`` (older
        admin builds, imports), link it to the Tours destination whose name
        matches the city text. Returns the fields to update, or None."""
        meta = raw_meta
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except (ValueError, TypeError):
                meta = None
        if not isinstance(meta, dict) or meta.get("tripType") != "tour":
            return None
        if destination_id:
            dest = db.query(models.Destination).filter(models.Destination.id == destination_id).first()
            if dest and (dest.destination_type or "tours") in ("tours", "both"):
                return None
        name = (destination or "").strip()
        if not name:
            return None
        match = (
            db.query(models.Destination)
            .filter(func.lower(models.Destination.name) == name.lower())
            .filter(models.Destination.destination_type.in_(["tours", "both"]))
            .first()
        )
        return {"destination_id": match.id, "destination": match.name} if match else None

    @staticmethod
    def _unique_slug(db: Session, base: str) -> str:
        slug = base
        n = 2
        while db.query(models.Trip).filter(models.Trip.slug == slug).first():
            slug = f"{base}-{n}"
            n += 1
        return slug

    @staticmethod
    def _sync_departure_from_dates(db: Session, trip: models.Trip) -> None:
        """A trip's own start/end date is what the admin sets while creating or
        editing it — but "Scheduled Open Travel Packages" on the public site and
        the admin Calendar both read real Tour rows (Manage Dates), not this
        field. Without this, a trip saved with a date silently never shows up
        anywhere until someone manually adds a matching date via Manage Dates.
        So: the first time a trip gets a start_date, auto-create the matching
        Tour row from it — after that, Manage Dates/the Calendar own it (this
        never runs again once the trip has at least one Tour, so it won't touch
        or duplicate whatever the admin has already scheduled by hand)."""
        try:
            if not trip.start_date:
                return
            tours = db.query(models.Tour).filter(models.Tour.trip_id == trip.id).all()
            if tours:
                # Only a trip's single, unbooked departure follows the trip's
                # dates. Rewriting every departure (as before) collapsed all of
                # a trip's dates onto one day, booked ones included (found in
                # platform tests 25/11). Several departures or any booking →
                # Manage dates owns them.
                live = [t for t in tours if t.status != "cancelled"]
                if len(live) == 1 and not (live[0].booked_slots or 0):
                    live[0].departure_date = trip.start_date
                    live[0].return_date = trip.end_date or trip.start_date
                    db.commit()
                return
            TourCRUD.create(db, {
                "trip_id": trip.id,
                "departure_date": trip.start_date,
                "return_date": trip.end_date or trip.start_date,
                "available_slots": trip.max_pax or 10,
                "status": "scheduled",
            })
        except Exception as e:
            logger.warning("_sync_departure_from_dates failed for trip %s: %s", getattr(trip, 'id', None), e)
            try:
                db.rollback()
            except Exception:
                pass

    @staticmethod
    def _is_catalogue_metadata(raw) -> bool:
        """Catalogue trips ("Trip is Offered" = Catalogue in the admin wizard) are
        kept in the inventory without dates."""
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except (ValueError, TypeError):
                return False
        return isinstance(raw, dict) and raw.get("tripOffered") == "catalogue"

    @staticmethod
    def update_trip(db: Session, trip: models.Trip, data: dict) -> models.Trip:
        # The route drops None values (exclude_none), so "no dates" can't be sent
        # as null. When the admin saves a trip as Catalogue, clear any stored
        # dates explicitly — otherwise a trip switched from dated to Catalogue
        # keeps its old start/end date and the trips site keeps showing it.
        if TripService._is_catalogue_metadata(data.get("trip_metadata")):
            data["start_date"] = None
            data["end_date"] = None
        old_slug = trip.slug
        if "slug" in data and data["slug"]:
            target_slug = _slugify(data["slug"])
            slug = target_slug
            n = 2
            while db.query(models.Trip).filter(models.Trip.slug == slug, models.Trip.id != trip.id).first():
                slug = f"{target_slug}-{n}"
                n += 1
            data["slug"] = slug
        link = TripService._tour_city_link(
            db,
            data.get("trip_metadata", trip.trip_metadata),
            data.get("destination", trip.destination),
            data.get("destination_id", trip.destination_id),
        )
        if link:
            data.update(link)
        trip = TripCRUD.update(db, trip, data)
        TripService._redirect_old_slug(db, trip, old_slug)
        TripService._sync_departure_from_dates(db, trip)
        return trip

    @staticmethod
    def _redirect_old_slug(db: Session, trip: models.Trip, old_slug: Optional[str]) -> None:
        """Slug change: /trips/{old} keeps working through a 301 to the new URL
        (client feedback 05/12 C4, stored in CMS page ``url-redirects``). City
        tours live on the Tours site, not under /trips: no redirect. Never
        breaks the save — failures are logged (url_redirects.safe_*)."""
        try:
            new_slug = trip.slug
            if not old_slug or not new_slug or new_slug == old_slug:
                return
            if str(_parse_trip_metadata(trip).get("tripType") or "").strip().lower() == "tour":
                return
            from . import url_redirects
            url_redirects.safe_record_redirect(db, url_redirects.trip_path(old_slug), url_redirects.trip_path(new_slug))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Trip %s slug redirect bookkeeping failed: %s", getattr(trip, "id", None), exc)

    @staticmethod
    def publish_trip(db: Session, trip_id: str) -> tuple[models.Trip, bool]:
        """Returns (trip, should_notify_subscribers). Notification is intentionally
        NOT sent here — the caller (FastAPI route) schedules it as a background task
        so publishing responds immediately instead of waiting on outbound email."""
        trip = TripCRUD.get_by_id(db, trip_id)
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found")
        was_public = _is_public_trip(trip, _parse_trip_metadata(trip))
        # Live first (client feedback 05/12 #21); the ES/FR versions are
        # (re)generated afterwards by the caller's background task, which sets
        # translations_ready back to True once every language succeeded.
        trip = TripCRUD.update(db, trip, {"status": models.TripStatus.UPCOMING, "translations_ready": False})
        should_notify = (not was_public) and _is_public_trip(trip, _parse_trip_metadata(trip)) and bool(trip.slug)
        return trip, should_notify


class DestinationService:
    @staticmethod
    def create_destination(db: Session, data: dict) -> models.Destination:
        if not data.get("slug"):
            data = {**data, "slug": DestinationService._unique_slug(db, _slugify(data["name"]))}
        return DestinationCRUD.create(db, data)

    @staticmethod
    def _unique_slug(db: Session, base: str) -> str:
        slug = base
        n = 2
        while db.query(models.Destination).filter(models.Destination.slug == slug).first():
            slug = f"{base}-{n}"
            n += 1
        return slug


# ════════════════════════════════════════
#  BOOKING SERVICE
# ════════════════════════════════════════
class BookingService:
    @staticmethod
    def create_booking(
        db: Session, data: schemas.BookingCreate, customer_id: str
    ) -> models.Booking:
        tour = TourCRUD.get_by_id(db, data.tour_id)
        if not tour:
            raise HTTPException(status_code=404, detail="Tour not found")
        if (tour.available_slots - tour.booked_slots) < 1:
            raise HTTPException(status_code=400, detail="No available slots")

        discount = None
        total_price = data.total_price
        if data.discount_code:
            discount = DiscountCRUD.get_by_code(db, data.discount_code)
            if not discount:
                raise HTTPException(status_code=400, detail="Invalid discount code")
            if discount.expires_at:
                exp = discount.expires_at
                if exp.tzinfo is not None:
                    exp = exp.replace(tzinfo=None)
                if exp < datetime.utcnow():
                    raise HTTPException(status_code=400, detail="Discount code expired")
            if discount.max_uses and discount.used_count >= discount.max_uses:
                raise HTTPException(status_code=400, detail="Discount usage limit reached")
            if discount.type == "percent":
                total_price = total_price * (1 - discount.value / 100)
            else:
                total_price = max(0.0, total_price - discount.value)

        booking_data = {
            "tour_id": data.tour_id,
            "customer_id": customer_id,
            "total_price": round(total_price, 2),
            "deposit_paid": 0.0,
            "balance_due": round(total_price, 2),
            "notes": data.notes,
            "discount_id": discount.id if discount else None,
            # One departure slot is taken below; balance_due_date is filled in
            # by BookingCRUD.create (client feedback 26/11).
            "pax_count": 1,
        }
        booking = BookingCRUD.create(db, booking_data)
        if discount:
            DiscountCRUD.increment_usage(db, discount)
        tour = TourCRUD.update(db, tour, {"booked_slots": tour.booked_slots + 1})
        enqueue_and_broadcast(db, "availability.updated", {
            "tour_id": tour.id, "trip_id": tour.trip_id,
            "available_slots": tour.available_slots, "booked_slots": tour.booked_slots,
        })
        invoice_number = f"INV-{booking.id[:8].upper()}"
        invoice = InvoiceCRUD.create(db, booking.id, invoice_number)
        enqueue_and_broadcast(db, "invoice.created", {
            "id": invoice.id, "booking_id": booking.id, "invoice_number": invoice_number,
        })
        # CRM (platform tests 25/11 §3.4): link the booking to an opportunity
        # (before the confirmation email, whose hook would link it without a source).
        from .crm_links import safe_sync_booking
        safe_sync_booking(db, booking.id, source="Admin booking")
        db.refresh(booking)
        EmailService.send_booking_confirmation(db, booking.id)
        return booking

    @staticmethod
    def confirm_booking(db: Session, booking_id: str) -> models.Booking:
        booking = BookingCRUD.get_by_id(db, booking_id)
        if not booking:
            raise HTTPException(status_code=404, detail="Booking not found")
        return BookingCRUD.update_status(db, booking, models.BookingStatus.CONFIRMED)

    @staticmethod
    def cancel_booking(db: Session, booking_id: str) -> models.Booking:
        booking = BookingCRUD.get_by_id(db, booking_id)
        if not booking:
            raise HTTPException(status_code=404, detail="Booking not found")
        if booking.status == models.BookingStatus.COMPLETED:
            raise HTTPException(status_code=400, detail="Cannot cancel a completed booking")
        tour = TourCRUD.get_by_id(db, booking.tour_id)
        if tour:
            tour = TourCRUD.update(db, tour, {"booked_slots": max(0, tour.booked_slots - 1)})
            enqueue_and_broadcast(db, "availability.updated", {
                "tour_id": tour.id, "trip_id": tour.trip_id,
                "available_slots": tour.available_slots, "booked_slots": tour.booked_slots,
            })
        return BookingCRUD.update_status(db, booking, models.BookingStatus.CANCELLED)


def _promote_contact_to_customer(db: Session, email: Optional[str]) -> None:
    """Mark the CRM contact for this email as CUSTOMER. Called only once a
    payment actually succeeds (plan Step 5 — fixes a prior bug where the
    public booking flow marked someone CUSTOMER at booking *creation*, before
    payment was confirmed, with no reversion if it later failed).

    Also fires BOOKING_COMPLETED and CONTACT_STATUS_CHANGED on the marketing
    automation bus (plan Step 11) — the one choke point both the synchronous
    Stripe confirm and the webhook path call through, so an automation
    listening for either trigger fires exactly once regardless of which path
    actually confirmed the payment.
    """
    if not email:
        return
    try:
        contact = db.query(models.Contact).filter(models.Contact.email == email).first()
        if contact and contact.status != models.ContactStatus.CUSTOMER:
            contact.status = models.ContactStatus.CUSTOMER
            db.commit()
    except Exception as contact_err:
        db.rollback()
        logger.warning("Contact promotion to CUSTOMER failed for %s: %s", email, contact_err)

    try:
        from sqlalchemy import text as _text
        row = db.execute(_text("SELECT id FROM brevo.contacts WHERE email = :email"), {"email": email}).fetchone()
        if row:
            from backend.brevo_services.app import automation_bus, models as brevo_models
            automation_bus.emit(db, brevo_models.AutomationTriggerType.BOOKING_COMPLETED, row[0])
            automation_bus.emit(db, brevo_models.AutomationTriggerType.CONTACT_STATUS_CHANGED, row[0])
    except Exception as bus_err:
        logger.warning("Automation bus emit failed for %s: %s", email, bus_err)


# ════════════════════════════════════════
#  PAYMENT SERVICE
# ════════════════════════════════════════
class PaymentService:
    @staticmethod
    def create_stripe_intent(
        db: Session,
        booking_id: str,
        amount: float,
        currency: str = "usd",
        idempotency_key: Optional[str] = None,
        customer_email: Optional[str] = None,
    ) -> dict:
        if not settings.STRIPE_SECRET_KEY:
            raise HTTPException(status_code=503, detail="Stripe not configured")

        # 2. Payment must be processed only after a booking is created
        booking = BookingCRUD.get_by_id(db, booking_id)
        if not booking:
            raise HTTPException(status_code=404, detail="Booking record not found. Payment can only be created for existing bookings.")

        # Idempotency check
        if idempotency_key:
            existing = PaymentCRUD.get_by_idempotency_key(db, idempotency_key)
            if existing:
                return {
                    "client_secret": None,
                    "payment_intent_id": existing.stripe_payment_intent_id or existing.provider_ref,
                    "status": existing.status,
                    "amount": existing.amount,
                    "currency": existing.currency,
                    "message": "Duplicate payment request intercepted via idempotency key",
                }

        user = UserCRUD.get_by_id(db, booking.customer_id) if booking.customer_id else None
        cust_name = user.full_name if user else None
        cust_email = customer_email or (user.email if user else None)

        try:
            from .integrations.stripe import StripeClient
            result = StripeClient.create_payment_intent(
                amount_cents=int(amount * 100),
                currency=currency,
                metadata={"booking_id": booking_id, "customer_id": booking.customer_id or ""},
                idempotency_key=idempotency_key,
                receipt_email=cust_email,
            )

            payment = PaymentCRUD.create(db, {
                "booking_id": booking_id,
                "amount": amount,
                "currency": currency.upper(),
                "method": "stripe",
                "status": "pending",
                "provider_ref": result["payment_intent_id"],
                "stripe_payment_intent_id": result["payment_intent_id"],
                "idempotency_key": idempotency_key,
                "customer_name": cust_name,
                "customer_email": cust_email,
            })
            result["payment_id"] = payment.id
            return result
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @staticmethod
    def create_stripe_checkout_session(
        db: Session,
        booking_id: str,
        amount: float,
        currency: str = "usd",
        success_url: str = None,
        cancel_url: str = None,
        idempotency_key: Optional[str] = None,
        customer_email: Optional[str] = None,
    ) -> dict:
        if not settings.STRIPE_SECRET_KEY:
            raise HTTPException(status_code=503, detail="Stripe not configured")

        booking = BookingCRUD.get_by_id(db, booking_id)
        if not booking:
            raise HTTPException(status_code=404, detail="Booking record not found. Payment can only be created for existing bookings.")

        if idempotency_key:
            existing = PaymentCRUD.get_by_idempotency_key(db, idempotency_key)
            if existing:
                return {
                    "session_id": existing.stripe_checkout_session_id,
                    "status": existing.status,
                    "message": "Duplicate checkout request intercepted via idempotency key",
                }

        user = UserCRUD.get_by_id(db, booking.customer_id) if booking.customer_id else None
        cust_name = user.full_name if user else None
        cust_email = customer_email or (user.email if user else None)

        s_url = success_url or f"{settings.FRONTEND_URL}/booking/success?booking_id={booking_id}"
        c_url = cancel_url or f"{settings.FRONTEND_URL}/booking/cancel?booking_id={booking_id}"

        try:
            from .integrations.stripe import StripeClient
            result = StripeClient.create_checkout_session(
                booking_id=booking_id,
                amount_cents=int(amount * 100),
                currency=currency,
                success_url=s_url,
                cancel_url=c_url,
                customer_email=cust_email,
                idempotency_key=idempotency_key,
            )

            payment = PaymentCRUD.create(db, {
                "booking_id": booking_id,
                "amount": amount,
                "currency": currency.upper(),
                "method": "stripe_checkout",
                "status": "pending",
                "provider_ref": result.get("session_id"),
                "stripe_checkout_session_id": result.get("session_id"),
                "stripe_payment_intent_id": result.get("payment_intent_id"),
                "idempotency_key": idempotency_key,
                "customer_name": cust_name,
                "customer_email": cust_email,
            })
            result["payment_id"] = payment.id
            return result
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @staticmethod
    def confirm_payment_intent(db: Session, payment_intent_id: str) -> dict:
        """Synchronous confirmation path used by the public booking flow right after
        the browser calls stripe.confirmCardPayment(). Re-fetches the PaymentIntent
        from Stripe (never trusts the client's claimed status) so a booking is only
        marked paid once Stripe itself confirms success. This exists alongside the
        webhook (handle_stripe_webhook) rather than replacing it — the webhook is the
        durable path if the user closes the tab before this call completes; this call
        gives the browser an immediate answer instead of waiting on webhook delivery,
        which real Stripe events can't reach on a local/unexposed dev server anyway.
        """
        if not settings.STRIPE_SECRET_KEY:
            raise HTTPException(status_code=503, detail="Stripe not configured")

        from .integrations.stripe import StripeClient
        stripe = StripeClient._get_stripe()
        try:
            intent = stripe.PaymentIntent.retrieve(payment_intent_id)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Could not verify payment: {e}")

        intent_status = intent.get("status") if hasattr(intent, "get") else getattr(intent, "status", None)

        payment = PaymentCRUD.get_by_stripe_intent_id(db, payment_intent_id)
        if not payment:
            raise HTTPException(status_code=404, detail="Payment not found for this payment intent")

        booking = BookingCRUD.get_by_id(db, payment.booking_id)

        if intent_status == "succeeded":
            if payment.status != "completed":
                charges = (intent.get("charges") or {}).get("data", []) if hasattr(intent, "get") else []
                receipt_url = charges[0].get("receipt_url") if charges else None
                PaymentCRUD.update_status(db, payment, "completed", provider_ref=payment_intent_id)
                if receipt_url:
                    payment.receipt_url = receipt_url
                    db.commit()
                if booking:
                    BookingCRUD.update_status(db, booking, models.BookingStatus.CONFIRMED)
                    booking.deposit_paid = booking.total_price
                    booking.balance_due = 0.0
                    db.commit()
                    _promote_contact_to_customer(db, payment.customer_email)
                    try:
                        EmailService.send_booking_confirmation(db, booking.id)
                        EmailService.send_payment_receipt(db, payment.id)
                        EmailService.send_invoice(db, booking.id)
                    except Exception as email_err:
                        logger.warning("Error sending confirmation/receipt email: %s", email_err)
                try:
                    enqueue_and_broadcast(db, "payment.completed", {
                        "id": payment.id, "booking_id": payment.booking_id, "amount": payment.amount,
                    })
                except Exception as broadcast_err:
                    db.rollback()
                    logger.warning("Realtime broadcast failed for payment %s: %s", payment.id, broadcast_err)
        elif intent_status in ("requires_payment_method", "canceled"):
            PaymentCRUD.update_status(db, payment, "failed")

        return {
            "status": intent_status,
            "paymentStatus": payment.status,
            "bookingId": payment.booking_id,
            "bookingStatus": booking.status.value if booking and hasattr(booking.status, "value") else (booking.status if booking else None),
        }

    @staticmethod
    def handle_stripe_webhook(db: Session, payload: bytes, sig_header: str) -> dict:
        if not settings.STRIPE_SECRET_KEY:
            raise HTTPException(status_code=503, detail="Stripe not configured")
        try:
            from .integrations.stripe import StripeClient
            event = StripeClient.construct_webhook_event(payload, sig_header)
            event_type = event.get("type")

            if event_type == "payment_intent.succeeded":
                intent = event.get("data", {}).get("object", {})
                intent_id = intent.get("id")
                booking_id = intent.get("metadata", {}).get("booking_id")
                
                # Extract receipt URL if available
                charges = intent.get("charges", {}).get("data", [])
                receipt_url = charges[0].get("receipt_url") if charges else intent.get("receipt_url")

                # What Stripe actually collected (07/12: compared with what was due).
                received = intent.get("amount_received")
                if received is None:
                    received = intent.get("amount")
                received = (received / 100.0) if isinstance(received, (int, float)) else None
                intent_currency = intent.get("currency")

                # Check if this intent belongs to a personalized payment link
                plink_id = intent.get("metadata", {}).get("payment_link_id")
                plink_token = intent.get("metadata", {}).get("payment_link_token")
                if plink_id or plink_token:
                    link = None
                    if plink_id:
                        link = db.query(models.PaymentLink).filter(models.PaymentLink.id == plink_id).first()
                    if not link and plink_token:
                        link = db.query(models.PaymentLink).filter(models.PaymentLink.token == plink_token).first()
                    if link and link.status != "paid":
                        if amount_matches(received, link.amount, intent_currency, link.currency):
                            from .crud import PaymentLinkCRUD
                            PaymentLinkCRUD.mark_paid(db, link, "stripe", intent_id or "stripe_webhook")
                        else:
                            logger.error("Stripe intent %s: %s %s does not match payment link %s (%s %s)",
                                         intent_id, received, intent_currency, link.id, link.amount, link.currency)

                payments = []
                if intent_id:
                    p = PaymentCRUD.get_by_stripe_intent_id(db, intent_id)
                    if p:
                        payments.append(p)
                if not payments and booking_id:
                    # Only a pending card payment of that booking, without an intent
                    # of its own and for the same amount — never every payment of
                    # the booking (07/12).
                    payments = [
                        p for p in PaymentCRUD.get_by_booking(db, booking_id)
                        if p.status == "pending"
                        and str(p.method or "").lower() in ("stripe", "card")
                        and not p.stripe_payment_intent_id
                        and received is not None
                        and abs(float(p.amount or 0.0) - received) < 0.01
                    ][:1]

                for payment in payments:
                    # Repeated / late deliveries of the same event: already done.
                    if payment.status in ("completed", "partially_refunded", "refunded"):
                        continue
                    if not amount_matches(received, payment.amount, intent_currency, payment.currency):
                        logger.error("Stripe intent %s: %s %s does not match payment %s (%s %s) — not marked paid",
                                     intent_id, received, intent_currency, payment.id, payment.amount, payment.currency)
                        continue
                    PaymentCRUD.update_status(db, payment, "completed", provider_ref=intent_id)
                    if receipt_url:
                        payment.receipt_url = receipt_url
                    if intent_id:
                        payment.stripe_payment_intent_id = intent_id
                    db.commit()

                    # Payment-link payments were fully handled by mark_paid()
                    # above. They now carry their booking_id (client feedback
                    # 26/11), but must not trigger the whole-booking "paid in
                    # full" handling below, which they never did before.
                    if payment.payment_link_id:
                        continue

                    booking = BookingCRUD.get_by_id(db, payment.booking_id)
                    if booking:
                        BookingCRUD.update_status(db, booking, models.BookingStatus.CONFIRMED)
                        booking.deposit_paid = booking.total_price
                        booking.balance_due = 0.0
                        db.commit()
                        _promote_contact_to_customer(db, payment.customer_email)

                        # Automatically sync supplier payable if supplier exists
                        try:
                            suppliers = db.query(models.Supplier).all()
                            if suppliers:
                                target_supplier = suppliers[0]
                                existing_sp = db.query(models.SupplierPayment).filter(
                                    models.SupplierPayment.booking_id == booking.id
                                ).first()
                                if not existing_sp:
                                    SupplierPaymentCRUD.create(db, {
                                        "supplier_id": target_supplier.id,
                                        "booking_id": booking.id,
                                        "supplier_name": target_supplier.name,
                                        "amount_payable": round(booking.total_price * 0.7, 2), # 70% payable to supplier
                                        "currency": payment.currency,
                                        "payment_status": "paid",
                                        "settlement_status": "unsettled",
                                    })
                        except Exception as sup_err:
                            logger.warning("Error auto-syncing supplier payment: %s", sup_err)

                        try:
                            EmailService.send_booking_confirmation(db, booking.id)
                            EmailService.send_payment_receipt(db, payment.id)
                            EmailService.send_invoice(db, booking.id)
                        except Exception as email_err:
                            logger.warning("Error sending confirmation/receipt email: %s", email_err)

            elif event_type == "payment_intent.payment_failed":
                intent = event.get("data", {}).get("object", {})
                intent_id = intent.get("id")
                booking_id = intent.get("metadata", {}).get("booking_id")

                payment = PaymentCRUD.get_by_stripe_intent_id(db, intent_id) if intent_id else None
                if payment:
                    PaymentCRUD.update_status(db, payment, "failed")
                
                if booking_id:
                    booking = BookingCRUD.get_by_id(db, booking_id)
                    if booking:
                        last_err = intent.get("last_payment_error", {}).get("message", "Payment failed")
                        booking.notes = (booking.notes or "") + f"\n[Stripe Payment Failed]: {last_err}"
                        db.commit()

            elif event_type in ("charge.refunded", "payment_intent.refunded"):
                obj = event.get("data", {}).get("object", {})
                intent_id = obj.get("payment_intent") or obj.get("id")
                amount_refunded = (obj.get("amount_refunded") or obj.get("amount") or 0) / 100.0
                is_full = obj.get("refunded", False) or (obj.get("status") == "succeeded")

                payment = PaymentCRUD.get_by_stripe_intent_id(db, intent_id) if intent_id else None
                if payment:
                    refund_status = "refunded" if is_full or (amount_refunded >= payment.amount) else "partial"
                    PaymentCRUD.update_refund_info(db, payment, refund_status, amount_refunded)
                    booking = BookingCRUD.get_by_id(db, payment.booking_id)
                    if booking:
                        booking.balance_due = min(booking.total_price, booking.balance_due + amount_refunded)
                        db.commit()

            elif event_type == "payment_intent.canceled":
                intent = event.get("data", {}).get("object", {})
                intent_id = intent.get("id")
                payment = PaymentCRUD.get_by_stripe_intent_id(db, intent_id) if intent_id else None
                if payment:
                    PaymentCRUD.update_status(db, payment, "cancelled")

            return {"status": "processed", "event_type": event_type}
        except Exception as e:
            logger.error("Error handling Stripe webhook: %s", str(e), exc_info=True)
            raise HTTPException(status_code=400, detail=str(e))

    @staticmethod
    def create_paypal_order(
        db: Session, booking_id: str, amount: float, currency: str = "USD"
    ) -> dict:
        if not settings.PAYPAL_CLIENT_ID:
            raise HTTPException(status_code=503, detail="PayPal not configured")
        try:
            from .integrations.paypal import PayPalClient
            result = PayPalClient.create_order(amount=amount, currency=currency)
            PaymentCRUD.create(db, {
                "booking_id": booking_id,
                "amount": amount,
                "currency": currency,
                "method": "paypal",
                "status": "pending",
                "provider_ref": result["order_id"],
            })
            return result
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @staticmethod
    def capture_paypal_order(db: Session, order_id: str) -> dict:
        if not settings.PAYPAL_CLIENT_ID:
            raise HTTPException(status_code=503, detail="PayPal not configured")
        try:
            from .integrations.paypal import PayPalClient, PayPalInstrumentDeclinedError
            result = PayPalClient.capture_order(order_id)
            payment = (
                db.query(models.Payment)
                .filter(models.Payment.provider_ref == order_id)
                .first()
            )
            # PayPal can return a capture in a non-final state (e.g. PENDING, for
            # review holds) — only mark the booking paid/confirmed once PayPal
            # itself reports the capture as COMPLETED, for the amount that
            # was due (07/12).
            if (
                payment
                and result.get("status") == "COMPLETED"
                and not amount_matches(result.get("amount"), payment.amount, result.get("currency"), payment.currency)
            ):
                logger.error(
                    "PayPal capture %s: captured %s %s, payment %s expected %s %s — not confirmed",
                    order_id, result.get("amount"), result.get("currency"), payment.id, payment.amount, payment.currency,
                )
                raise HTTPException(status_code=400, detail="The amount paid does not match the amount due. Please contact us.")
            if payment and result.get("status") == "COMPLETED":
                if result.get("capture_id"):
                    payment.provider_ref = result["capture_id"]
                PaymentCRUD.update_status(db, payment, "completed")
                booking = BookingCRUD.get_by_id(db, payment.booking_id)
                if booking:
                    BookingCRUD.update_status(db, booking, models.BookingStatus.CONFIRMED)
                    try:
                        EmailService.send_booking_confirmation(db, booking.id)
                    except Exception as err:
                        logger.warning("Error sending booking confirmation email: %s", err)
                    try:
                        EmailService.send_payment_receipt(db, payment.id)
                        EmailService.send_invoice(db, booking.id)
                    except Exception as email_err:
                        logger.warning("Error sending receipt/invoice email: %s", email_err)
            elif payment:
                PaymentCRUD.update_status(db, payment, "pending")
            return result
        except PayPalInstrumentDeclinedError:
            # PayPal declined this specific funding source (card/balance/bank)
            # — not a config bug. Prefixed so the frontend can detect it and
            # send the buyer back into PayPal to pick a different payment
            # method, instead of showing a hard failure.
            raise HTTPException(
                status_code=422,
                detail="INSTRUMENT_DECLINED: Your payment method was declined. Please try a different card or payment method.",
            )
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))


def amount_matches(paid, due, paid_currency=None, due_currency=None) -> bool:
    """Release readiness 07/12 (P0): a provider's confirmation only marks a
    payment / payment link paid when the amount (and currency, when both are
    known) is the one that was due. Unknown paid amount = not verified."""
    if paid is None or due is None:
        return False
    try:
        if float(paid) + 0.01 < float(due):
            return False
    except (TypeError, ValueError):
        return False
    if paid_currency and due_currency and str(paid_currency).upper() != str(due_currency).upper():
        return False
    return True


# ════════════════════════════════════════
#  GUIDE SERVICE
# ════════════════════════════════════════
class GuideService:
    @staticmethod
    def assign_guide(db: Session, tour_id: str, guide_id: str) -> models.GuideAssignment:
        if not TourCRUD.get_by_id(db, tour_id):
            raise HTTPException(status_code=404, detail="Tour not found")
        if not GuideCRUD.get_by_id(db, guide_id):
            raise HTTPException(status_code=404, detail="Guide not found")
        assignment = GuideCRUD.create_assignment(db, guide_id=guide_id, tour_id=tour_id)
        tour = TourCRUD.get_by_id(db, tour_id)
        TourCRUD.update(db, tour, {"guide_id": guide_id})
        return assignment

    @staticmethod
    def update_assignment(
        db: Session, assignment_id: str, new_status: str
    ) -> models.GuideAssignment:
        assignment = GuideCRUD.get_assignment_by_id(db, assignment_id)
        if not assignment:
            raise HTTPException(status_code=404, detail="Assignment not found")
        data: dict = {"status": new_status}
        if new_status == "accepted":
            data["confirmed_at"] = datetime.utcnow()
        return GuideCRUD.update_assignment(db, assignment, data)


# ════════════════════════════════════════
#  SUPPLIER SERVICE
# ════════════════════════════════════════
class SupplierService:
    @staticmethod
    def create_supplier(db: Session, data: schemas.SupplierCreate) -> models.Supplier:
        return SupplierCRUD.create(db, data.model_dump())

    @staticmethod
    def add_service(
        db: Session, supplier_id: str, data: schemas.SupplierServiceCreate
    ) -> models.SupplierService:
        if not SupplierCRUD.get_by_id(db, supplier_id):
            raise HTTPException(status_code=404, detail="Supplier not found")
        return SupplierCRUD.add_service(db, supplier_id, data.model_dump())


# ════════════════════════════════════════
#  EMAIL SERVICE
# ════════════════════════════════════════
class EmailService:
    @staticmethod
    def _send(to: str, subject: str, body: str) -> bool:
        """body may be plain text or HTML — both render fine as an HTML email body.
        Returns True only if a send attempt completed without raising; failures are
        logged (never silently swallowed) so delivery problems stay visible."""
        if settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASS:
            try:
                # Shared SMTP client (plan Step 19) — this service's own
                # integrations/smtp.py was a near-identical duplicate.
                from backend.brevo_services.app.integrations.smtp import SMTPClient
                if SMTPClient.send(to=to, subject=subject, body=body):
                    return True
                logger.warning("SMTP send to %s returned falsy without raising", to)
            except Exception:
                logger.exception("SMTP send to %s failed", to)

        if not settings.BREVO_API_KEY:
            return False
        try:
            from .integrations.brevo import BrevoClient
            BrevoClient.send_transactional(to=to, subject=subject, body=body)
            return True
        except Exception:
            logger.exception("Brevo send to %s failed", to)
            return False

    @staticmethod
    def _custom(db: Session, key: str, lang: Optional[str], variables: dict, subject: str, html: str):
        """Admin → Email templates (client feedback 02/11 #13): the admin's
        version of this built-in email if they customised it; None if they
        switched it off; otherwise the built-in (subject, html) unchanged."""
        try:
            from . import email_registry as reg

            res = reg.resolve(db, key, lang, variables)
        except Exception:
            logger.exception("Email registry lookup failed for %s", key)
            return subject, html
        if res == reg.DISABLED:
            logger.info("Email %s disabled in Admin → Email templates", key)
            return None
        return res if isinstance(res, tuple) else (subject, html)

    @staticmethod
    def _booking_vars_full(trip_name, booking_id, customer_name, lang, trip_url, departure, ret, travelers, paid, currency) -> dict:
        from . import email_registry as reg
        from .email_templates import _money, _fmt_date

        code = reg.normalize_lang(lang)
        labels = {
            "en": ("Trip", "Departure", "Return", "Travellers", "Booking", "Amount paid"),
            "es": ("Viaje", "Salida", "Regreso", "Viajeros", "Reserva", "Importe pagado"),
            "fr": ("Voyage", "Départ", "Retour", "Voyageurs", "Réservation", "Montant payé"),
        }[code]
        data = EmailService._vars_booking(
            trip_name, booking_id, customer_name, lang, trip_url,
            departure_date=departure, return_date=ret, travelers=str(travelers), amount_paid=_money(paid, currency),
        )
        data["booking_details"] = reg.details_table(list(zip(labels, (
            trip_name, data.get("departure_date"), data.get("return_date"), data.get("travelers"),
            data.get("booking_ref"), data.get("amount_paid"),
        ))))
        return data

    @staticmethod
    def _payment_vars(trip_name, booking_id, customer_name, lang, trip_url, paid, balance, currency) -> dict:
        from . import email_registry as reg
        from .email_templates import _money

        code = reg.normalize_lang(lang)
        labels = {
            "en": ("Booking", "Amount paid", "Remaining balance"),
            "es": ("Reserva", "Importe pagado", "Saldo pendiente"),
            "fr": ("Réservation", "Montant payé", "Solde restant"),
        }[code]
        data = EmailService._vars_booking(
            trip_name, booking_id, customer_name, lang, trip_url,
            amount_paid=_money(paid, currency), balance_due=_money(balance or 0.0, currency),
        )
        data["payment_details"] = reg.details_table(list(zip(labels, (data["booking_ref"], data["amount_paid"], data["balance_due"]))))
        return data

    @staticmethod
    def _reminder_vars(trip_name, booking_id, customer_name, lang, trip_url, amount_due, due_date, currency) -> dict:
        from .email_templates import _money

        return EmailService._vars_booking(
            trip_name, booking_id, customer_name, lang, trip_url,
            amount_due=_money(amount_due, currency), due_date=due_date,
        )

    @staticmethod
    def _payment_key(db: Session, booking_id: str, balance: float, payment_id: Optional[str] = None) -> str:
        """deposit_received / payment_receipt / final_payment_received."""
        if (balance or 0) <= 0.005:
            return "final_payment_received"
        try:
            q = db.query(models.Payment).filter(models.Payment.booking_id == booking_id, models.Payment.status == "completed")
            if q.count() <= 1:
                return "deposit_received"
        except Exception:
            pass
        return "payment_receipt"

    @staticmethod
    def _vars_booking(trip_name, booking_id, customer_name, lang, trip_url=None, **extra) -> dict:
        from . import email_registry as reg
        from .email_templates import _fmt_date

        labels = {"en": "View your trip", "es": "Ver tu viaje", "fr": "Voir votre voyage"}
        code = reg.normalize_lang(lang)
        data = {
            "first_name": (customer_name or "").split(" ")[0],
            "trip_name": trip_name or "",
            "booking_ref": f"#{(booking_id or '')[:8].upper()}",
            "trip_url": trip_url or "",
            "trip_button": reg.button_html(labels[code], trip_url) if trip_url else "",
        }
        for k, v in extra.items():
            # date or datetime → DD/MM/YYYY (a bare `date` used to print as YYYY-MM-DD).
            data[k] = _fmt_date(v, lang=code) if isinstance(v, (datetime, date)) else v
        return data

    @staticmethod
    def has_notification_been_sent(
        db: Session, booking_id: str, notification_type: str, recipient_email: str, reference_id: Optional[str] = None
    ) -> bool:
        """Checks the persistent BookingNotification ledger to prevent duplicate emails."""
        try:
            q = db.query(models.BookingNotification).filter(
                models.BookingNotification.booking_id == booking_id,
                models.BookingNotification.notification_type == notification_type,
                models.BookingNotification.recipient_email == recipient_email,
                models.BookingNotification.status == "sent",
            )
            if reference_id is not None:
                q = q.filter(models.BookingNotification.reference_id == reference_id)
            return q.first() is not None
        except Exception as e:
            logger.warning("Error checking notification ledger: %s", e)
            return False

    @staticmethod
    def record_notification(
        db: Session,
        booking_id: str,
        booking_type: str,
        notification_type: str,
        recipient_email: str,
        reference_id: Optional[str] = None,
        language: str = "en",
        status: str = "sent",
        error_message: Optional[str] = None,
    ):
        """Records an email delivery attempt into the BookingNotification ledger."""
        try:
            entry = models.BookingNotification(
                booking_id=booking_id,
                booking_type=booking_type,
                notification_type=notification_type,
                recipient_email=recipient_email,
                reference_id=reference_id,
                language=language or "en",
                status=status,
                error_message=error_message,
            )
            db.add(entry)
            db.commit()
        except Exception as e:
            db.rollback()
            logger.warning("Failed to record booking notification: %s", e)

    @staticmethod
    def _booking_trip_and_tour(db: Session, booking: models.Booking):
        tour = db.query(models.Tour).filter(models.Tour.id == booking.tour_id).first()
        trip = db.query(models.Trip).filter(models.Trip.id == tour.trip_id).first() if tour else None
        return trip, tour

    @staticmethod
    def send_booking_confirmation(db: Session, booking_id: str, booking_type: str = "regular", lang: Optional[str] = None) -> bool:
        """Sends booking confirmation email after a booking is confirmed (regular trip or MOT).
        Deduplicated per recipient via BookingNotification."""
        from .email_templates import booking_confirmation_email

        if booking_type == "mot":
            booking = db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id).first()
            if not booking or not booking.customer_email:
                return False
            if booking.status == models.MOTBookingStatus.CANCELLED:
                return False
            cfg = booking.config or (db.query(models.MOTTripConfig).filter(models.MOTTripConfig.id == booking.config_id).first() if booking.config_id else None)
            trip_title = (cfg.title if cfg else None) or "Your Custom Journey"
            destination = (cfg.destination if cfg else None) or "Destination"
            trip_slug = cfg.slug if cfg else ""
            trip_url = f"{settings.TRIPS_SITE_URL}/make-your-own-trip/{trip_slug}" if trip_slug else None
            effective_lang = lang or booking.source_language or "en"
            recipient = booking.customer_email

            if EmailService.has_notification_been_sent(db, booking.id, "booking_confirmation", recipient, booking.id):
                return False

            subject, html = booking_confirmation_email(
                customer_name=booking.customer_name or "Traveler",
                trip_name=trip_title,
                destination=destination,
                departure_date=booking.start_date,
                return_date=booking.end_date,
                duration_days=cfg.min_days if cfg else None,
                travelers=booking.num_pax or 1,
                meeting_point=None,
                hero_image=cfg.hero_image if cfg else None,
                booking_id=booking.id,
                amount_paid=booking.paid_amount or 0.0,
                currency=booking.currency or "EUR",
                payment_method=booking.payment_provider or "card",
                transaction_id=booking.stripe_payment_intent_id,
                trip_url=trip_url,
                lang=effective_lang,
            )
            out = EmailService._custom(db, "booking_confirmation", effective_lang, EmailService._booking_vars_full(
                trip_title, booking.id, booking.customer_name, effective_lang, trip_url,
                booking.start_date, booking.end_date, booking.num_pax or 1, booking.paid_amount or 0.0, booking.currency or "EUR",
            ), subject, html)
            if out is None:
                return False
            subject, html = out
            ok = EmailService._send(recipient, subject, html)
            EmailService.record_notification(
                db, booking.id, "mot", "booking_confirmation", recipient, booking.id, effective_lang,
                status="sent" if ok else "failed"
            )
            return ok

        # Regular booking flow
        booking = BookingCRUD.get_by_id(db, booking_id)
        if not booking or booking.status == models.BookingStatus.CANCELLED:
            return False
        user = UserCRUD.get_by_id(db, booking.customer_id)
        if not user or not user.email:
            return False
        trip, tour = EmailService._booking_trip_and_tour(db, booking)
        effective_lang = lang or booking.source_language or "en"
        recipient = user.email

        if EmailService.has_notification_been_sent(db, booking.id, "booking_confirmation", recipient, booking.id):
            return False

        subject, html = booking_confirmation_email(
            customer_name=user.full_name or user.email,
            trip_name=(trip.title if trip else None) or "Your trip",
            destination=trip.destination if trip else "",
            departure_date=tour.departure_date if tour else None,
            return_date=tour.return_date if tour else None,
            duration_days=trip.duration_days if trip else None,
            travelers=len(booking.participants) or 1,
            meeting_point=None,
            hero_image=trip.cover_image if trip else None,
            booking_id=booking.id,
            amount_paid=booking.deposit_paid or booking.total_price or 0.0,
            currency="EUR",
            payment_method="card",
            transaction_id=None,
            trip_url=f"{settings.TRIPS_SITE_URL}/trips/{trip.slug}" if trip and trip.slug else None,
            lang=effective_lang,
        )
        out = EmailService._custom(db, "booking_confirmation", effective_lang, EmailService._booking_vars_full(
            (trip.title if trip else None) or "Your trip", booking.id, user.full_name or user.email, effective_lang,
            f"{settings.TRIPS_SITE_URL}/trips/{trip.slug}" if trip and trip.slug else None,
            tour.departure_date if tour else None, tour.return_date if tour else None,
            len(booking.participants) or 1, booking.deposit_paid or booking.total_price or 0.0, "EUR",
        ), subject, html)
        if out is None:
            return False
        subject, html = out
        ok = EmailService._send(recipient, subject, html)
        EmailService.record_notification(
            db, booking.id, "regular", "booking_confirmation", recipient, booking.id, effective_lang,
            status="sent" if ok else "failed"
        )
        # Participant tasks (client 02/11 #4): registration / post-deposit stage emails.
        try:
            from .participant_tasks import on_booking_event

            on_booking_event(db, booking.id)
        except Exception:
            logger.exception("participant task hook failed")
        return ok

    @staticmethod
    def send_payment_receipt(
        db: Session,
        payment_id: Optional[str] = None,
        booking_type: str = "regular",
        booking_id: Optional[str] = None,
        amount_paid: Optional[float] = None,
        payment_method: Optional[str] = None,
        transaction_id: Optional[str] = None,
        lang: Optional[str] = None,
    ) -> bool:
        """Sends payment receipt after a payment succeeds (Stripe, PayPal, Bank).
        Deduplicated per payment ID or reference in BookingNotification."""
        from .email_templates import payment_receipt_email

        if booking_type == "mot":
            booking = db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id).first()
            if not booking or booking.status == models.MOTBookingStatus.CANCELLED:
                return False
            recipient = booking.customer_email
            if not recipient:
                return False

            ref_id = transaction_id or str(amount_paid or booking.paid_amount) or booking.id
            if EmailService.has_notification_been_sent(db, booking.id, "payment_receipt", recipient, ref_id):
                return False

            cfg = booking.config or (db.query(models.MOTTripConfig).filter(models.MOTTripConfig.id == booking.config_id).first() if booking.config_id else None)
            trip_name = (cfg.title if cfg else None) or "Your Custom Journey"
            trip_url = f"{settings.TRIPS_SITE_URL}/make-your-own-trip/{cfg.slug}" if cfg and cfg.slug else None
            effective_lang = lang or booking.source_language or "en"

            subject, html = payment_receipt_email(
                customer_name=booking.customer_name or "Traveler",
                trip_name=trip_name,
                booking_id=booking.id,
                amount_paid=amount_paid or booking.paid_amount or 0.0,
                currency=booking.currency or "EUR",
                payment_method=payment_method or booking.payment_provider or "card",
                transaction_id=transaction_id or booking.stripe_payment_intent_id,
                pending_balance=booking.pending_balance or 0.0,
                paid_at=datetime.now(timezone.utc),
                receipt_url=None,
                trip_url=trip_url,
                invoice_url=None,
                lang=effective_lang,
            )
            balance = booking.pending_balance or 0.0
            key = "final_payment_received" if balance <= 0.005 else "payment_receipt"
            out = EmailService._custom(db, key, effective_lang, EmailService._payment_vars(
                trip_name, booking.id, booking.customer_name, effective_lang, trip_url,
                amount_paid or booking.paid_amount or 0.0, balance, booking.currency or "EUR",
            ), subject, html)
            if out is None:
                return False
            subject, html = out
            ok = EmailService._send(recipient, subject, html)
            EmailService.record_notification(
                db, booking.id, "mot", "payment_receipt", recipient, ref_id, effective_lang,
                status="sent" if ok else "failed"
            )
            return ok

        # Regular booking payment
        if not payment_id:
            return False
        payment = PaymentCRUD.get_by_id(db, payment_id)
        if not payment or payment.status != "completed":
            return False
        booking = BookingCRUD.get_by_id(db, payment.booking_id)
        if not booking or booking.status == models.BookingStatus.CANCELLED:
            return False
        user = UserCRUD.get_by_id(db, booking.customer_id)
        recipient = payment.customer_email or (user.email if user else None)
        if not recipient:
            return False

        if EmailService.has_notification_been_sent(db, booking.id, "payment_receipt", recipient, payment.id):
            return False

        trip, _tour = EmailService._booking_trip_and_tour(db, booking)
        effective_lang = lang or booking.source_language or "en"
        trip_name = (trip.title if trip else None) or "Your trip"
        trip_url = f"{settings.TRIPS_SITE_URL}/trips/{trip.slug}" if trip and trip.slug else None
        invoice_url = f"{settings.APP_URL}/we-travel/api/v1/public/bookings/{booking.id}/invoice.pdf"

        subject, html = payment_receipt_email(
            customer_name=payment.customer_name or (user.full_name if user else None) or recipient,
            trip_name=trip_name,
            booking_id=booking.id,
            amount_paid=payment.amount,
            currency=payment.currency or "EUR",
            payment_method=payment.method or "card",
            transaction_id=payment.stripe_payment_intent_id or payment.provider_ref,
            pending_balance=booking.balance_due or 0.0,
            paid_at=payment.created_at,
            receipt_url=payment.receipt_url,
            trip_url=trip_url,
            invoice_url=invoice_url,
            lang=effective_lang,
        )
        balance = booking.balance_due or 0.0
        out = EmailService._custom(
            db, EmailService._payment_key(db, booking.id, balance, payment.id), effective_lang,
            EmailService._payment_vars(
                trip_name, booking.id, payment.customer_name or (user.full_name if user else None) or recipient,
                effective_lang, trip_url, payment.amount, balance, payment.currency or "EUR",
            ), subject, html)
        if out is None:
            return False
        subject, html = out
        ok = EmailService._send(recipient, subject, html)
        EmailService.record_notification(
            db, booking.id, "regular", "payment_receipt", recipient, payment.id, effective_lang,
            status="sent" if ok else "failed"
        )
        # Participant tasks (client 02/11 #4): the deposit unlocks post-deposit + health stages.
        try:
            from .participant_tasks import on_booking_event

            on_booking_event(db, booking.id)
        except Exception:
            logger.exception("participant task hook failed")
        return ok

    @staticmethod
    def send_payment_reminder(
        db: Session,
        booking_id: str,
        amount_due: float,
        due_date: Optional[datetime],
        currency: str = "EUR",
        installment_name: Optional[str] = None,
        is_auto_charge: bool = False,
        pending_balance: Optional[float] = None,
        schedule_row_id: Optional[str] = None,
        booking_type: str = "regular",
        lang: Optional[str] = None,
    ) -> bool:
        """Sends payment reminder 1 week before the next payment is due.
        Deduplicated by schedule_row_id or due date string."""
        from .email_templates import payment_reminder_email

        ref_id = schedule_row_id or (due_date.strftime("%Y-%m-%d") if due_date else "final_balance")

        if booking_type == "mot":
            b = db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id).first()
            if not b or not b.customer_email or b.status == models.MOTBookingStatus.CANCELLED:
                return False
            recipient = b.customer_email
            if EmailService.has_notification_been_sent(db, b.id, "payment_reminder", recipient, ref_id):
                return False

            cfg = b.config or (db.query(models.MOTTripConfig).filter(models.MOTTripConfig.id == b.config_id).first() if b.config_id else None)
            trip_name = (cfg.title if cfg else None) or "Your Custom Journey"
            trip_url = f"{settings.TRIPS_SITE_URL}/make-your-own-trip/{cfg.slug}" if cfg and cfg.slug else None
            effective_lang = lang or b.source_language or "en"

            subject, html = payment_reminder_email(
                customer_name=b.customer_name or "Traveler",
                trip_name=trip_name,
                booking_id=b.id,
                amount_due=amount_due,
                due_date=due_date,
                currency=currency,
                installment_name=installment_name,
                is_auto_charge=is_auto_charge,
                pending_balance=pending_balance or b.pending_balance,
                trip_url=trip_url,
                lang=effective_lang,
            )
            out = EmailService._custom(db, "payment_reminder", effective_lang, EmailService._reminder_vars(
                trip_name, b.id, b.customer_name, effective_lang, trip_url, amount_due, due_date, currency,
            ), subject, html)
            if out is None:
                return False
            subject, html = out
            ok = EmailService._send(recipient, subject, html)
            EmailService.record_notification(
                db, b.id, "mot", "payment_reminder", recipient, ref_id, effective_lang,
                status="sent" if ok else "failed"
            )
            return ok

        # Regular booking
        booking = BookingCRUD.get_by_id(db, booking_id)
        if not booking or booking.status == models.BookingStatus.CANCELLED:
            return False
        user = UserCRUD.get_by_id(db, booking.customer_id)
        if not user or not user.email:
            return False
        recipient = user.email
        if EmailService.has_notification_been_sent(db, booking.id, "payment_reminder", recipient, ref_id):
            return False

        trip, _tour = EmailService._booking_trip_and_tour(db, booking)
        trip_name = (trip.title if trip else None) or "Your trip"
        trip_url = f"{settings.TRIPS_SITE_URL}/trips/{trip.slug}" if trip and trip.slug else None
        effective_lang = lang or booking.source_language or "en"

        subject, html = payment_reminder_email(
            customer_name=user.full_name or user.email,
            trip_name=trip_name,
            booking_id=booking.id,
            amount_due=amount_due,
            due_date=due_date,
            currency=currency,
            installment_name=installment_name or "Remaining balance",
            is_auto_charge=is_auto_charge,
            pending_balance=pending_balance or booking.balance_due,
            trip_url=trip_url,
            lang=effective_lang,
        )
        out = EmailService._custom(db, "payment_reminder", effective_lang, EmailService._reminder_vars(
            trip_name, booking.id, user.full_name or user.email, effective_lang, trip_url, amount_due, due_date, currency,
        ), subject, html)
        if out is None:
            return False
        subject, html = out
        ok = EmailService._send(recipient, subject, html)
        EmailService.record_notification(
            db, booking.id, "regular", "payment_reminder", recipient, ref_id, effective_lang,
            status="sent" if ok else "failed"
        )
        return ok

    @staticmethod
    def send_pre_departure_reminder(
        db: Session,
        booking_id: str,
        trip_name: str,
        departure_date: datetime,
        destination: Optional[str] = None,
        booking_type: str = "regular",
        lang: Optional[str] = None,
    ) -> int:
        """Sends the exact 7-day pre-departure reminder email to all confirmed participants
        for a particular trip. Deduplicated by departure date string."""
        from .email_templates import pre_departure_reminder_email

        dep_str = departure_date.strftime("%Y-%m-%d") if departure_date else "7d"
        recipients_sent = 0

        if booking_type == "mot":
            booking = db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id).first()
            if not booking or booking.status == models.MOTBookingStatus.CANCELLED:
                return 0
            effective_lang = lang or booking.source_language or "en"
            cfg = booking.config or (db.query(models.MOTTripConfig).filter(models.MOTTripConfig.id == booking.config_id).first() if booking.config_id else None)
            trip_url = f"{settings.TRIPS_SITE_URL}/make-your-own-trip/{cfg.slug}" if cfg and cfg.slug else None

            # Gather all participant emails
            email_targets = []
            if booking.customer_email:
                email_targets.append((booking.customer_name or "Traveler", booking.customer_email))
            try:
                import json
                pax_list = json.loads(booking.passenger_details_json or "[]")
                for p in pax_list:
                    p_email = p.get("email")
                    p_name = f"{p.get('first_name', '')} {p.get('last_name', '')}".strip() or "Traveler"
                    if p_email and p_email.lower() != (booking.customer_email or "").lower():
                        email_targets.append((p_name, p_email))
            except Exception:
                pass

            for name, email in email_targets:
                if EmailService.has_notification_been_sent(db, booking.id, "departure_reminder_7d", email, dep_str):
                    continue
                subject, html = pre_departure_reminder_email(
                    customer_name=name,
                    trip_name=trip_name,
                    departure_date=departure_date,
                    destination=destination,
                    booking_id=booking.id,
                    trip_url=trip_url,
                    lang=effective_lang,
                )
                out = EmailService._custom(db, "pre_departure_reminder", effective_lang, EmailService._vars_booking(
                    trip_name, booking.id, name, effective_lang, trip_url, departure_date=departure_date,
                ), subject, html)
                if out is None:
                    continue
                subject, html = out
                ok = EmailService._send(email, subject, html)
                EmailService.record_notification(
                    db, booking.id, "mot", "departure_reminder_7d", email, dep_str, effective_lang,
                    status="sent" if ok else "failed"
                )
                if ok:
                    recipients_sent += 1
            return recipients_sent

        # Regular booking
        booking = BookingCRUD.get_by_id(db, booking_id)
        if not booking or booking.status != models.BookingStatus.CONFIRMED:
            return 0
        user = UserCRUD.get_by_id(db, booking.customer_id)
        effective_lang = lang or booking.source_language or "en"
        trip, _tour = EmailService._booking_trip_and_tour(db, booking)
        trip_url = f"{settings.TRIPS_SITE_URL}/trips/{trip.slug}" if trip and trip.slug else None

        email_targets = []
        if user and user.email:
            email_targets.append((user.full_name or "Traveler", user.email))
        for p in booking.participants:
            if p.email and (not user or p.email.lower() != user.email.lower()):
                email_targets.append((f"{p.first_name} {p.last_name}".strip() or "Traveler", p.email))

        for name, email in email_targets:
            if EmailService.has_notification_been_sent(db, booking.id, "departure_reminder_7d", email, dep_str):
                continue
            subject, html = pre_departure_reminder_email(
                customer_name=name,
                trip_name=trip_name,
                departure_date=departure_date,
                destination=destination,
                booking_id=booking.id,
                trip_url=trip_url,
                lang=effective_lang,
            )
            out = EmailService._custom(db, "pre_departure_reminder", effective_lang, EmailService._vars_booking(
                trip_name, booking.id, name, effective_lang, trip_url, departure_date=departure_date,
            ), subject, html)
            if out is None:
                continue
            subject, html = out
            ok = EmailService._send(email, subject, html)
            EmailService.record_notification(
                db, booking.id, "regular", "departure_reminder_7d", email, dep_str, effective_lang,
                status="sent" if ok else "failed"
            )
            if ok:
                recipients_sent += 1
        return recipients_sent

    @staticmethod
    def send_departure_reminders(db: Session, target_days: int = 7) -> dict:
        """Finds all trips and MOT bookings departing in exactly target_days (default 7 days)
        and sends the 7-day pre-departure reminder email to all confirmed participants."""
        from datetime import date as dt_date
        today = dt_date.today()
        target_departure = today + timedelta(days=target_days)
        sent_count = 0
        trips_processed = 0

        # 1. Regular trips: query tours departing on target_departure
        tours = db.query(models.Tour).filter(
            models.Tour.status == "scheduled",
            models.Tour.departure_date.isnot(None),
        ).all()

        for tour in tours:
            dep_date = tour.departure_date.date() if hasattr(tour.departure_date, "date") else tour.departure_date
            if dep_date != target_departure:
                continue

            trip = tour.trip or (db.query(models.Trip).filter(models.Trip.id == tour.trip_id).first() if tour.trip_id else None)
            trip_title = (trip.title if trip else None) or "Your Architectural Journey"
            destination = (trip.destination if trip else None) or ""

            # Only confirmed bookings for this tour
            confirmed_bookings = db.query(models.Booking).filter(
                models.Booking.tour_id == tour.id,
                models.Booking.status == models.BookingStatus.CONFIRMED,
            ).all()

            for b in confirmed_bookings:
                n = EmailService.send_pre_departure_reminder(
                    db, b.id, trip_title, tour.departure_date, destination=destination, booking_type="regular"
                )
                sent_count += n
            trips_processed += 1

        # 2. MOT bookings departing on target_departure
        mot_confirmed_statuses = [
            models.MOTBookingStatus.FULLY_PAID,
            models.MOTBookingStatus.PAID_DEPOSIT,
        ]
        mot_bookings = db.query(models.MOTBooking).filter(
            models.MOTBooking.status.in_(mot_confirmed_statuses),
            models.MOTBooking.start_date.isnot(None),
        ).all()

        for mb in mot_bookings:
            dep_date = mb.start_date.date() if hasattr(mb.start_date, "date") else mb.start_date
            if dep_date != target_departure:
                continue
            cfg = mb.config or (db.query(models.MOTTripConfig).filter(models.MOTTripConfig.id == mb.config_id).first() if mb.config_id else None)
            trip_title = (cfg.title if cfg else None) or "Your Custom Journey"
            destination = (cfg.destination if cfg else None) or ""

            n = EmailService.send_pre_departure_reminder(
                db, mb.id, trip_title, mb.start_date, destination=destination, booking_type="mot"
            )
            sent_count += n
            trips_processed += 1

        return {"trips_processed": trips_processed, "emails_sent": sent_count, "target_days": target_days}

    @staticmethod
    def send_payment_reminders(db: Session, lookahead_days: int = 7) -> dict:
        """Finds installments and balances due in exactly lookahead_days (1 week) and sends
        payment reminder emails to participants."""
        from datetime import date as dt_date
        today = dt_date.today()
        target_due = today + timedelta(days=lookahead_days)
        reminders_sent = 0

        # 1. MOT payment schedules due in 7 days
        mot_due = db.query(models.MOTPaymentSchedule).filter(
            models.MOTPaymentSchedule.status.in_([models.MOTScheduleStatus.PENDING, models.MOTScheduleStatus.DUE]),
            models.MOTPaymentSchedule.due_date == target_due,
            models.MOTPaymentSchedule.amount > 0,
        ).all()

        for s in mot_due:
            b = s.mot_booking
            if not b or b.status == models.MOTBookingStatus.CANCELLED:
                continue
            auto = bool(getattr(b, "auto_charge_enabled", False) and getattr(b, "stripe_payment_method_id", None))
            ok = EmailService.send_payment_reminder(
                db=db,
                booking_id=b.id,
                amount_due=s.amount,
                due_date=datetime.combine(s.due_date, datetime.min.time()),
                currency=s.currency or "EUR",
                installment_name=s.name or "Upcoming installment",
                is_auto_charge=auto,
                pending_balance=b.pending_balance,
                schedule_row_id=s.id,
                booking_type="mot",
                lang=b.source_language,
            )
            if ok:
                s.status = models.MOTScheduleStatus.DUE
                s.reminder_sent_at = datetime.now(timezone.utc)
                reminders_sent += 1

        # 2. Regular trips: reminder lookahead_days before the booking's balance due
        # date. cf261126 payments: that is bookings.balance_due_date (departure −
        # Site settings booking.balanceDueDays, never before the booking date);
        # bookings without one fall back to the same rule from the departure.
        from .site_settings import compute_balance_due_date

        regular_bookings = db.query(models.Booking).filter(
            models.Booking.status == models.BookingStatus.CONFIRMED,
            models.Booking.balance_due > 0,
        ).all()

        for b in regular_bookings:
            balance_due_date = getattr(b, "balance_due_date", None)
            if balance_due_date is None:
                tour = b.tour or (db.query(models.Tour).filter(models.Tour.id == b.tour_id).first() if b.tour_id else None)
                if not tour or not tour.departure_date:
                    continue
                booked_on = b.created_at.date() if getattr(b, "created_at", None) else None
                balance_due_date = compute_balance_due_date(tour.departure_date, booked_on, db)
            if balance_due_date is None:
                continue
            if isinstance(balance_due_date, datetime):
                balance_due_date = balance_due_date.date()
            if balance_due_date == target_due:
                ok = EmailService.send_payment_reminder(
                    db=db,
                    booking_id=b.id,
                    amount_due=b.balance_due,
                    due_date=datetime.combine(balance_due_date, datetime.min.time()),
                    currency="EUR",
                    installment_name="Remaining Balance",
                    is_auto_charge=False,
                    pending_balance=b.balance_due,
                    schedule_row_id=f"regular-balance-{b.id}-{balance_due_date.strftime('%Y%m%d')}",
                    booking_type="regular",
                    lang=b.source_language,
                )
                if ok:
                    reminders_sent += 1

        db.commit()
        return {"reminders_sent": reminders_sent, "lookahead_days": lookahead_days}

    @staticmethod
    def run_all_scheduled_reminders(db: Session, target_days: int = 7) -> dict:
        """Master job called by periodic scheduler: runs 7-day pre-departure reminders
        and 1-week payment reminders across all bookings.

        Every caller passes ``target_days`` (Celery beat, the sub-app loop and
        POST /bookings/run-reminders) — it used to be missing from the signature,
        so each scheduled run raised a TypeError and no reminder was ever sent."""
        # Admin → Company & email settings → Automatic reminders (client
        # feedback 27/10 B2): both are OFF until the client switches them on.
        from .site_settings import get_setting

        switches = get_setting(db, "reminders")
        dep_res = (
            EmailService.send_departure_reminders(db, target_days=target_days)
            if switches.get("departureEnabled") else {"skipped": "pre-departure reminders are switched off"}
        )
        pay_res = (
            EmailService.send_payment_reminders(db, lookahead_days=target_days)
            if switches.get("paymentEnabled") else {"skipped": "payment reminders are switched off"}
        )
        return {
            "pre_departure": dep_res,
            "payment_reminders": pay_res,
        }

    @staticmethod
    def send_invoice(db: Session, booking_id: str):
        from .email_templates import invoice_email

        invoice = InvoiceCRUD.get_by_booking(db, booking_id)
        if not invoice:
            return
        booking = BookingCRUD.get_by_id(db, invoice.booking_id)
        if not booking:
            return
        user = UserCRUD.get_by_id(db, booking.customer_id)
        if not user:
            return
        trip, _tour = EmailService._booking_trip_and_tour(db, booking)
        payment = (
            db.query(models.Payment)
            .filter(models.Payment.booking_id == booking.id, models.Payment.status == "completed")
            .order_by(models.Payment.created_at.desc())
            .first()
        )
        currency = (payment.currency if payment else None) or "EUR"
        travelers = len(booking.participants) or 1

        line_items = [
            (
                (trip.title if trip else None) or "Trip package",
                f"{travelers} traveler{'s' if travelers != 1 else ''}",
                booking.total_price or 0.0,
            )
        ]

        subject, html = invoice_email(
            customer_name=(payment.customer_name if payment else None) or user.full_name or user.email,
            customer_email=user.email,
            invoice_number=invoice.number,
            booking_id=booking.id,
            trip_name=(trip.title if trip else None) or "Your trip",
            issued_at=invoice.issued_at,
            line_items=line_items,
            subtotal=booking.total_price or 0.0,
            tax_amount=None,
            total=booking.total_price or 0.0,
            currency=currency,
            payment_method=(payment.method if payment else None) or "—",
            transaction_id=(payment.stripe_payment_intent_id or payment.provider_ref) if payment else None,
            # Public, unauthenticated route — the guest-checkout customer this email
            # goes to has no portal login, unlike GET /api/v1/payments/invoices/{id}/pdf.
            download_url=f"{settings.APP_URL}/we-travel/api/v1/public/bookings/{booking.id}/invoice.pdf",
        )
        from . import email_registry as reg
        from .email_templates import _money

        inv_lang = booking.source_language or "en"
        inv_url = f"{settings.APP_URL}/we-travel/api/v1/public/bookings/{booking.id}/invoice.pdf"
        out = EmailService._custom(db, "invoice", inv_lang, {
            **EmailService._vars_booking((trip.title if trip else None) or "Your trip", booking.id, user.full_name or user.email, inv_lang),
            "invoice_number": invoice.number, "amount": _money(booking.total_price or 0.0, currency),
            "invoice_url": inv_url,
            "download_button": reg.button_html({"es": "Descargar la factura", "fr": "Télécharger la facture"}.get(reg.normalize_lang(inv_lang), "Download the invoice"), inv_url),
        }, subject, html)
        if out is None:
            return
        subject, html = out
        EmailService._send(user.email, subject, html)

    @staticmethod
    def send_welcome_email(db: Session, user_id: str):
        from .email_templates import welcome_email

        user = UserCRUD.get_by_id(db, user_id)
        if not user:
            return

        featured_trip = (
            db.query(models.Trip)
            .filter(models.Trip.status != models.TripStatus.DRAFT, models.Trip.slug.isnot(None))
            .order_by(models.Trip.created_at.desc())
            .first()
        )
        featured_image = None
        if featured_trip:
            metadata = _parse_trip_metadata(featured_trip)
            featured_image = featured_trip.cover_image or next(iter(metadata.get("gallery") or []), None)
            if not (featured_image and str(featured_image).startswith("http")):
                featured_image = None

        subject, html = welcome_email(
            customer_name=user.full_name or user.email,
            trips_url=settings.TRIPS_SITE_URL,
            featured_trip_name=(featured_trip.title or featured_trip.destination) if featured_trip and featured_image else None,
            featured_trip_image=featured_image,
        )
        from . import email_registry as reg

        out = EmailService._custom(db, "account_welcome", "en", {
            "first_name": (user.full_name or "").split(" ")[0], "site_url": settings.TRIPS_SITE_URL,
            "trip_button": reg.button_html("Discover our trips", f"{settings.TRIPS_SITE_URL}/trips"),
        }, subject, html)
        if out is None:
            return
        subject, html = out
        EmailService._send(user.email, subject, html)

    @staticmethod
    def send_password_reset(db: Session, user_id: str, token: str):
        user = UserCRUD.get_by_id(db, user_id)
        if user:
            reset_url = f"{settings.FRONTEND_URL}/?token={token}"
            EmailService._send(user.email, "Password Reset", f"Reset your password: {reset_url}")

    @staticmethod
    def _new_trip_email(db: Session, trip: models.Trip) -> tuple[str, str]:
        from .email_templates import _fmt_date, new_trip_email

        metadata = _parse_trip_metadata(trip)
        trip_name = trip.title or trip.destination or "a new trip"
        trip_url = f"{settings.TRIPS_SITE_URL}/trips/{trip.slug}"

        short_description = next(iter(_trip_description(trip, metadata)), "").strip()
        if len(short_description) > 220:
            short_description = short_description[:217].rsplit(" ", 1)[0] + "…"

        # DD/MM/YYYY in the email (client 25/11 #2.4); _trip_dates keeps its own format.
        if trip.start_date:
            dates_line = _fmt_date(trip.start_date) + (
                f" – {_fmt_date(trip.end_date)}" if trip.end_date else ""
            )
        else:
            dates_line = None
        dates_line = dates_line or _trip_dates(trip) or (
            f"{trip.duration_days} day{'s' if trip.duration_days != 1 else ''}" if trip.duration_days else None
        )
        price = _trip_price(trip, metadata)
        hero_image = trip.cover_image or next(iter(metadata.get("gallery") or []), None)

        return new_trip_email(
            trip_name=trip_name,
            destination=trip.destination or "",
            dates_label=dates_line,
            duration_days=trip.duration_days,
            price=price,
            hero_image=hero_image,
            description=short_description or None,
            trip_url=trip_url,
        )

    @staticmethod
    def notify_subscribers_of_new_trip(db: Session, trip: models.Trip):
        """Trip-service's newsletter subscribers (trip.newsletter_subscriptions) live in the
        same Postgres instance under a different schema, so we read them directly rather
        than adding a network hop to trip-service just to fetch a mailing list.

        Never raises — publishing a trip must succeed even if notifying subscribers
        fails outright (DB unreachable, SMTP down, etc). Each send is deduped per
        (trip, subscriber) via TripPublishNotification so retries/re-publishes never
        double-email someone who was already notified about this trip.
        """
        try:
            rows = db.execute(text("SELECT email FROM trip.newsletter_subscriptions")).fetchall()
        except Exception:
            logger.exception("Failed to load newsletter subscribers for trip %s", trip.id)
            return
        if not rows:
            return

        subject, body = EmailService._new_trip_email(db, trip)
        from . import email_registry as reg

        trip_link = f"{settings.TRIPS_SITE_URL}/trips/{trip.slug}" if trip.slug else settings.TRIPS_SITE_URL
        out = EmailService._custom(db, "new_trip_published", "en", {
            "trip_name": trip.title, "trip_url": trip_link,
            "trip_button": reg.button_html("Discover the trip", trip_link),
        }, subject, body)
        if out is None:
            return
        subject, body = out

        for (email,) in rows:
            try:
                already_sent = db.query(models.TripPublishNotification).filter_by(
                    trip_id=trip.id, subscriber_email=email
                ).first()
                if already_sent:
                    continue

                if not EmailService._send(email, subject, body):
                    logger.warning("New-trip email to %s for trip %s did not send; will retry next publish", email, trip.id)
                    continue

                db.add(models.TripPublishNotification(trip_id=trip.id, subscriber_email=email))
                db.commit()
            except IntegrityError:
                # Concurrent send already recorded this (trip, email) pair — not a duplicate send, just a race on the ledger.
                db.rollback()
            except Exception:
                db.rollback()
                logger.exception("Failed to notify subscriber %s about trip %s", email, trip.id)

    @staticmethod
    def notify_new_trip_background(trip_id: str):
        """Entry point for FastAPI BackgroundTasks. Background tasks run after the
        request's DB session has already been closed, so this opens its own
        short-lived session rather than reusing the request-scoped one."""
        db = SessionLocal()
        try:
            trip = TripCRUD.get_by_id(db, trip_id)
            if trip:
                EmailService.notify_subscribers_of_new_trip(db, trip)
        except Exception:
            logger.exception("New-trip notification background task failed for trip %s", trip_id)
        finally:
            db.close()


# ════════════════════════════════════════
#  AI SERVICE
# ════════════════════════════════════════
class AIService:
    @staticmethod
    def chat(
        db: Session, user_id: str, message: str, conversation_id: Optional[str] = None
    ) -> dict:
        if conversation_id:
            convo = AIConversationCRUD.get_by_id(db, conversation_id)
            if not convo:
                raise HTTPException(status_code=404, detail="Conversation not found")
        else:
            convo = AIConversationCRUD.create(db, user_id=user_id)

        AIConversationCRUD.add_message(db, convo.id, "user", message)

        reply = "AI features not configured — set OPENAI_API_KEY to enable."
        if settings.OPENAI_API_KEY:
            try:
                from .integrations.openai import OpenAIClient
                history = [
                    {"role": m.role, "content": m.content}
                    for m in convo.messages[:-1]
                ]
                reply = OpenAIClient.chat(message=message, history=history)
            except Exception:
                pass

        AIConversationCRUD.add_message(db, convo.id, "assistant", reply)
        return {"conversation_id": convo.id, "reply": reply}

    @staticmethod
    def store_knowledge(
        db: Session, title: str, content: str, source: Optional[str] = None
    ) -> models.KnowledgeDoc:
        return KnowledgeDocCRUD.create(db, {"title": title, "content": content, "source": source})

    @staticmethod
    def search_knowledge(db: Session, query: str) -> List[models.KnowledgeDoc]:
        docs = KnowledgeDocCRUD.get_all(db)
        q = query.lower()
        return [d for d in docs if q in d.content.lower() or q in d.title.lower()]


# ════════════════════════════════════════
#  PASSWORD RESET SERVICE
# ════════════════════════════════════════
class PasswordResetService:
    @staticmethod
    def request_reset(db: Session, email: str) -> None:
        user = UserCRUD.get_by_email(db, email)
        if not user:
            return  # silent — don't leak whether email exists
        PasswordResetCRUD.delete_for_user(db, user.id)
        token = secrets.token_urlsafe(32)
        expires_at = datetime.utcnow() + timedelta(hours=1)
        PasswordResetCRUD.create(db, user.id, token, expires_at)
        EmailService.send_password_reset(db, user.id, token)

    @staticmethod
    def reset_password(db: Session, token: str, new_password: str) -> None:
        prt = PasswordResetCRUD.get_by_token(db, token)
        if not prt or prt.used:
            raise HTTPException(status_code=400, detail="Invalid or expired reset token")
        expires = prt.expires_at
        if expires.tzinfo is not None:
            expires = expires.replace(tzinfo=None)
        if expires < datetime.utcnow():
            raise HTTPException(status_code=400, detail="Reset token expired")
        user = UserCRUD.get_by_id(db, prt.user_id)
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        UserCRUD.update(db, user, {"hashed_password": hash_password(new_password)})
        PasswordResetCRUD.mark_used(db, prt)


# ════════════════════════════════════════
#  PAYPAL WEBHOOK SERVICE
# ════════════════════════════════════════
class PayPalWebhookService:
    @staticmethod
    def handle(db: Session, payload: dict, headers: Optional[dict] = None, raw_body: Optional[bytes] = None) -> dict:
        # Release readiness 07/12 (P0): only verified events are processed. With
        # no PAYPAL_WEBHOOK_ID the webhook is refused (payments are still
        # confirmed by the server-side capture calls).
        if not settings.PAYPAL_WEBHOOK_ID:
            logger.error("PayPal webhook received but PAYPAL_WEBHOOK_ID is not configured — event refused")
            raise HTTPException(status_code=400, detail="PayPal webhook is not configured")
        from .integrations.paypal import PayPalClient
        try:
            verified = PayPalClient.verify_webhook_signature(headers or {}, raw_body or b"{}", settings.PAYPAL_WEBHOOK_ID)
        except Exception as e:
            logger.error("PayPal webhook signature verification failed: %s", str(e), exc_info=True)
            raise HTTPException(status_code=400, detail="Webhook signature verification failed")
        if not verified:
            raise HTTPException(status_code=400, detail="Invalid webhook signature")

        event_type = payload.get("event_type", "")
        # Only a COMPLETED capture is money received. CHECKOUT.ORDER.APPROVED
        # means the buyer approved the order, which still has to be captured —
        # it used to mark the payment paid (07/12).
        if event_type == "PAYMENT.CAPTURE.COMPLETED":
            resource = payload.get("resource", {})
            # For PAYMENT.CAPTURE.COMPLETED, resource.id is the CAPTURE id, not the
            # order id — the order id (which is what Payment.provider_ref holds
            # before capture) lives under supplementary_data.related_ids.order_id.
            capture_id = resource.get("id")
            order_id = resource.get("supplementary_data", {}).get("related_ids", {}).get("order_id")
            amount_obj = resource.get("amount") or {}
            try:
                captured = float(amount_obj.get("value"))
            except (TypeError, ValueError):
                captured = None
            captured_currency = amount_obj.get("currency_code")
            payment = None
            if capture_id:
                payment = db.query(models.Payment).filter(models.Payment.provider_ref == capture_id).first()
            if not payment and order_id:
                payment = db.query(models.Payment).filter(models.Payment.provider_ref == order_id).first()
            # Check if this PayPal event belongs to a personalized payment link
            custom_id = resource.get("custom_id")
            if custom_id and str(custom_id).startswith("plink:"):
                plink_tok = str(custom_id).split(":", 1)[1]
                link = db.query(models.PaymentLink).filter(models.PaymentLink.token == plink_tok).first()
                if link and link.status != "paid":
                    if amount_matches(captured, link.amount, captured_currency, link.currency):
                        from .crud import PaymentLinkCRUD
                        PaymentLinkCRUD.mark_paid(db, link, "paypal", capture_id or order_id or "paypal_webhook")
                    else:
                        logger.error("PayPal capture %s: %s %s does not match payment link %s (%s %s)",
                                     capture_id, captured, captured_currency, link.id, link.amount, link.currency)

            if payment and payment.status != "completed" and not amount_matches(
                captured, payment.amount, captured_currency, payment.currency
            ):
                logger.error("PayPal capture %s: %s %s does not match payment %s (%s %s) — not marked paid",
                             capture_id, captured, captured_currency, payment.id, payment.amount, payment.currency)
                payment = None
            if payment:
                if capture_id and payment.provider_ref != capture_id:
                    payment.provider_ref = capture_id
                if payment.status != "completed":
                    PaymentCRUD.update_status(db, payment, "completed")
                    booking = BookingCRUD.get_by_id(db, payment.booking_id)
                    if booking:
                        BookingCRUD.update_status(db, booking, models.BookingStatus.CONFIRMED)
                        try:
                            EmailService.send_booking_confirmation(db, booking.id)
                        except Exception as err:
                            logger.warning("Error sending booking confirmation email: %s", err)
                        try:
                            EmailService.send_payment_receipt(db, payment.id)
                            EmailService.send_invoice(db, booking.id)
                        except Exception as email_err:
                            logger.warning("Error sending receipt/invoice email: %s", email_err)
                    enqueue_and_broadcast(db, "payment.completed", {
                        "id": payment.id, "booking_id": payment.booking_id, "amount": payment.amount,
                    })
                db.commit()
        return {"status": "processed", "event_type": event_type}


# ════════════════════════════════════════
#  REFUND SERVICE
# ════════════════════════════════════════
class RefundService:
    @staticmethod
    def create_paypal_refund(
        db: Session, payment_id: str, amount: float, reason: Optional[str] = None
    ) -> dict:
        if not settings.PAYPAL_CLIENT_ID:
            raise HTTPException(status_code=503, detail="PayPal not configured")
        payment = PaymentCRUD.get_by_id(db, payment_id)
        if not payment:
            raise HTTPException(status_code=404, detail="Payment not found")
        if payment.status not in ("completed", "partial"):
            raise HTTPException(status_code=400, detail="Only completed or partially refunded payments can be refunded")
        if not payment.provider_ref:
            raise HTTPException(status_code=400, detail="Payment has no PayPal capture reference")
        try:
            from .integrations.paypal import PayPalClient
            result = PayPalClient.refund_capture(
                capture_id=payment.provider_ref, amount=amount, currency=payment.currency or "USD"
            )
            refund = RefundCRUD.create(db, payment_id=payment.id, amount=amount, reason=reason)
            RefundCRUD.update_status(db, refund, "completed" if result["status"] == "COMPLETED" else result["status"].lower())

            new_refunded = (payment.refunded_amount or 0.0) + amount
            new_status = "refunded" if new_refunded >= payment.amount else "partial"
            PaymentCRUD.update_refund_info(db, payment, new_status, new_refunded)

            return {"refund_id": refund.id, "provider_refund_id": result["refund_id"], "status": result["status"]}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @staticmethod
    def create_stripe_refund(
        db: Session, payment_id: str, amount: float, reason: Optional[str] = None, idempotency_key: Optional[str] = None
    ) -> dict:
        if not settings.STRIPE_SECRET_KEY:
            raise HTTPException(status_code=503, detail="Stripe not configured")
        payment = PaymentCRUD.get_by_id(db, payment_id)
        if not payment:
            raise HTTPException(status_code=404, detail="Payment not found")
        if payment.status not in ("completed", "partially_refunded"):
            raise HTTPException(status_code=400, detail="Only completed or partially refunded payments can be refunded")
        try:
            from .integrations.stripe import StripeClient
            target_intent = payment.stripe_payment_intent_id or payment.provider_ref
            result = StripeClient.create_refund(
                payment_intent_id=target_intent,
                amount_cents=int(amount * 100),
                reason=reason,
                idempotency_key=idempotency_key,
            )
            refund = RefundCRUD.create(db, payment_id=payment.id, amount=amount, reason=reason)
            RefundCRUD.update_status(db, refund, result["status"])

            new_refunded = (payment.refunded_amount or 0.0) + amount
            new_status = "refunded" if new_refunded >= payment.amount else "partial"
            PaymentCRUD.update_refund_info(db, payment, new_status, new_refunded)

            return {"refund_id": refund.id, "provider_refund_id": result["refund_id"], "status": result["status"]}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))


# ════════════════════════════════════════
#  PDF SERVICE
# ════════════════════════════════════════
class PDFService:
    @staticmethod
    def generate_invoice_pdf(db: Session, booking_id: str) -> bytes:
        booking = BookingCRUD.get_by_id(db, booking_id)
        if not booking:
            raise HTTPException(status_code=404, detail="Booking not found")
        invoice = InvoiceCRUD.get_by_booking(db, booking_id)
        if not invoice:
            raise HTTPException(status_code=404, detail="Invoice not found")
        user = UserCRUD.get_by_id(db, booking.customer_id)
        customer_email = user.email if user else "unknown"
        from .integrations.pdf import PDFClient
        return PDFClient.generate_invoice(
            invoice_number=invoice.number,
            booking_id=booking_id,
            customer_email=customer_email,
            total_price=booking.total_price,
            deposit_paid=booking.deposit_paid,
            balance_due=booking.balance_due,
            issued_at=invoice.issued_at,
        )


# ════════════════════════════════════════
#  PAYMENT ADMIN VIEW  (admin portal → Payments page)
# ════════════════════════════════════════
class PaymentAdminView:
    """Builds the admin Payments page rows/details from what is actually stored:
    Payment → Booking → Tour → Trip, plus the customer and participants. No
    placeholder values — anything not recorded is returned as None."""

    _PAID_STATUSES = {"completed", "partial", "partially_refunded", "refunded"}

    @staticmethod
    def _enum_value(v):
        return getattr(v, "value", v) if v is not None else None

    @staticmethod
    def _notes_phone(notes: Optional[str]) -> Optional[str]:
        # Public bookings store "Public site booking · <phone> · N traveler(s)" in notes.
        m = re.match(r"^Public site booking\s*·\s*(.*?)\s*·\s*\d+\s*traveler", notes or "")
        return (m.group(1).strip() or None) if m else None

    @classmethod
    def _base(cls, payment: models.Payment) -> dict:
        from .crud import _parse_trip_metadata

        out = {
            "id": payment.id,
            "booking_id": payment.booking_id,
            "amount": payment.amount or 0.0,
            "currency": payment.currency or "EUR",
            "method": payment.method or "",
            "status": payment.status or "",
            "provider_ref": payment.provider_ref,
            "stripe_payment_intent_id": payment.stripe_payment_intent_id,
            "stripe_checkout_session_id": payment.stripe_checkout_session_id,
            "receipt_url": payment.receipt_url,
            "refund_status": payment.refund_status or "none",
            "refunded_amount": payment.refunded_amount or 0.0,
            "idempotency_key": payment.idempotency_key,
            "customer_name": payment.customer_name,
            "customer_email": payment.customer_email,
            "created_at": payment.created_at,
            "paid_at": payment.paid_at,
            "payment_link_id": payment.payment_link_id,
            "balance_due_date": None, "pax_count": None,
            "booking_kind": None, "booking_language": None, "booking_status": None,
            "booking_date": None, "trip_title": None, "trip_slug": None,
            "trip_destination": None, "trip_ref": None, "departure_date": None,
            "return_date": None, "travelers": None, "customer_phone": None,
        }
        booking = payment.booking
        if not booking:
            return out

        tour = booking.tour
        trip = tour.trip if tour else None
        customer = booking.customer
        if trip:
            meta = _parse_trip_metadata(trip)
            out["booking_kind"] = "tour" if str(meta.get("tripType") or "").lower() == "tour" else "trip"
            out["trip_title"] = trip.title
            out["trip_slug"] = trip.slug
            out["trip_destination"] = trip.destination
            out["trip_ref"] = trip.trip_ref
        if tour:
            out["departure_date"] = tour.departure_date
            out["return_date"] = tour.return_date

        participants = list(booking.participants or [])
        if participants:
            out["travelers"] = len(participants)
        else:
            m = re.search(r"(\d+)\s*traveler", booking.notes or "")
            out["travelers"] = int(m.group(1)) if m else None

        if not out["customer_name"] and customer:
            out["customer_name"] = (
                customer.full_name
                or " ".join(x for x in (customer.first_name, customer.last_name) if x).strip()
                or None
            )
        if not out["customer_email"] and customer:
            out["customer_email"] = customer.email
        out["customer_phone"] = (
            (customer.phone if customer else None)
            or next((p.phone for p in participants if p.phone), None)
            or cls._notes_phone(booking.notes)
        )
        out["booking_language"] = booking.source_language
        out["booking_status"] = cls._enum_value(booking.status)
        out["booking_date"] = booking.created_at
        out["balance_due_date"] = booking.balance_due_date
        out["pax_count"] = booking.pax_count
        return out

    @classmethod
    def list_view(cls, db: Session, skip: int = 0, limit: int = 100) -> List[dict]:
        from sqlalchemy.orm import joinedload, selectinload

        rows = (
            db.query(models.Payment)
            .options(
                joinedload(models.Payment.booking).options(
                    joinedload(models.Booking.tour).joinedload(models.Tour.trip),
                    joinedload(models.Booking.customer),
                    selectinload(models.Booking.participants),
                )
            )
            .order_by(models.Payment.created_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )
        return [cls._base(p) for p in rows]

    @classmethod
    def detail_view(cls, db: Session, payment_id: str) -> dict:
        payment = PaymentCRUD.get_by_id(db, payment_id)
        if not payment:
            raise HTTPException(status_code=404, detail="Payment not found")
        out = cls._base(payment)
        out.update({
            "package_name": None, "package_price": None, "discount_code": None,
            "discount_type": None, "discount_value": None, "total_price": None,
            "balance_due": None, "amount_paid": None, "total_refunded": None,
            "invoice_number": None, "booking_notes": None,
            "participants": [], "booking_payments": [], "refunds": [],
        })
        booking = payment.booking
        if not booking:
            return out

        pkg, disc, inv = booking.package, booking.discount, booking.invoice
        if pkg:
            out["package_name"], out["package_price"] = pkg.name, pkg.price
        if disc:
            out["discount_code"], out["discount_type"], out["discount_value"] = disc.code, disc.type, disc.value
        out["total_price"] = booking.total_price
        out["balance_due"] = booking.balance_due
        out["invoice_number"] = inv.number if inv else None
        out["booking_notes"] = booking.notes

        for p in booking.participants or []:
            addons = []
            if p.extra_data:
                try:
                    addons = (json.loads(p.extra_data) or {}).get("addons") or []
                except (ValueError, TypeError):
                    addons = []
            out["participants"].append({
                "name": " ".join(x for x in (p.first_name, p.last_name) if x).strip() or None,
                "email": p.email,
                "phone": p.phone,
                "passport_number": p.passport_number,
                "dob": p.dob.isoformat() if p.dob else None,
                "addons": addons,
            })

        siblings = sorted(booking.payments or [], key=lambda x: x.created_at or datetime.min.replace(tzinfo=timezone.utc))
        paid = 0.0
        refunded = 0.0
        for s in siblings:
            out["booking_payments"].append({
                "id": s.id, "amount": s.amount, "currency": s.currency, "method": s.method,
                "status": s.status, "provider_ref": s.provider_ref,
                "refunded_amount": s.refunded_amount or 0.0,
                "created_at": s.created_at.isoformat() if s.created_at else None,
                "paid_at": s.paid_at.isoformat() if s.paid_at else None,
            })
            if (s.status or "") in cls._PAID_STATUSES:
                paid += s.amount or 0.0
            refunded += s.refunded_amount or 0.0
            for r in s.refunds or []:
                out["refunds"].append({
                    "id": r.id, "payment_id": r.payment_id, "amount": r.amount,
                    "reason": r.reason, "status": r.status,
                })
        out["amount_paid"] = round(paid, 2)
        out["total_refunded"] = round(refunded, 2)
        return out


_TRIP_MONTH_NAMES = {
    "january": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4,
    "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9, "october": 10, "oct": 10,
    "november": 11, "nov": 11, "december": 12, "dec": 12,
}


def _parse_loose_date(text: str):
    """Best-effort port of the free-text date parsing in resolveTripDates (tripUtils.js)."""
    if not text:
        return None
    clean = re.sub(r"(\d+)(st|nd|rd|th)", r"\1", str(text), flags=re.IGNORECASE)
    clean = re.sub(r"^(from|to)\s+", "", clean.strip(), flags=re.IGNORECASE).strip()
    for fmt in ("%d %B %Y", "%d %B", "%B %d %Y", "%B %d", "%d %b %Y", "%d %b", "%b %d %Y", "%b %d"):
        try:
            parsed = datetime.strptime(clean, fmt)
            if "%Y" not in fmt:
                parsed = parsed.replace(year=datetime.now().year)
            return parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _resolve_trip_metadata_dates(trip):
    """Mirrors the trip_metadata fallback in resolveTripDates (tripUtils.js) for trips
    with no start_date/end_date columns and no scheduled tours."""
    if not trip.trip_metadata:
        return None, None
    try:
        meta = json.loads(trip.trip_metadata) if isinstance(trip.trip_metadata, str) else trip.trip_metadata
    except (ValueError, TypeError):
        return None, None
    if not isinstance(meta, dict):
        return None, None

    def _to_aware(value):
        if not value:
            return None
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None

    start = _to_aware(meta.get("departure_date"))
    end = _to_aware(meta.get("return_date"))

    dep_text = meta.get("departure_text") or meta.get("departure_time_text")
    ret_text = meta.get("return_time_text")
    if not start and dep_text:
        start = _parse_loose_date(dep_text)
        if ret_text:
            end = _parse_loose_date(ret_text)

    months = meta.get("months")
    if not start and isinstance(months, list) and months:
        month_idx = _TRIP_MONTH_NAMES.get(str(months[0]).strip().lower())
        if month_idx is not None:
            year = datetime.now().year
            start = datetime(year, month_idx, 1, tzinfo=timezone.utc)
            last_idx = _TRIP_MONTH_NAMES.get(str(months[-1]).strip().lower(), month_idx)
            if last_idx == 12:
                end = datetime(year, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
            else:
                end = datetime(year, last_idx + 1, 1, tzinfo=timezone.utc) - timedelta(seconds=1)

    return start, end


# ════════════════════════════════════════
#  ANALYTICS SERVICE
# ════════════════════════════════════════
# Client feedback 26/11 (dashboard D4): every figure on the admin dashboard
# comes from stored records — nothing is parsed out of inquiry messages and
# nothing is estimated.
#  - Revenue = money actually received: we_travel.payments in a paid status
#    (crud.PAID_STATUSES) net of refunds, plus paid MOT instalments
#    (mot_payment_schedules.status = PAID; MOT never writes `payments` rows).
#    It is reported per currency and dated by paid_at.
#  - Bookings = regular bookings + MOT bookings. Web-form inquiries are not
#    bookings and are never counted.
_DASHBOARD_DEACTIVATED_TRIP_STATUSES = {"archived", "cancelled", "deactivated"}
_DASHBOARD_TRIP_TYPE_TO_STATUS = {"open": "active", "past": "past", "catalogue": "upcoming"}


def _dashboard_aware(value):
    """The value as an aware UTC datetime (a naive value is taken as UTC), so
    dates stored at UTC midnight serialise as "...T00:00:00+00:00"."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    return None


def _dashboard_iso(value):
    value = _dashboard_aware(value)
    return value.isoformat() if value else None


def _dashboard_currency(value) -> str:
    # Same convention as PaymentAdminView (the Payments page): a row stored
    # without a currency is shown as EUR.
    return (str(value or "").strip().upper() or "EUR")[:8]


class AnalyticsService:
    @staticmethod
    def get_dashboard_stats(db: Session) -> dict:
        """GET /analytics/dashboard. Keeps the legacy DashboardStats keys (the
        Reports page reads total_bookings / confirmed_bookings / total_revenue)
        and adds the real per-currency revenue, MOT bookings, upcoming
        departures and the latest transactions."""
        from sqlalchemy.orm import joinedload
        from .crud import _status_key, trip_type_of

        now = datetime.now(timezone.utc)
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

        trips = db.query(models.Trip).options(joinedload(models.Trip.tours)).all()
        trip_info = {}
        for trip in trips:
            meta = _parse_trip_metadata(trip)
            status_key = _status_key(trip)
            trip_type = trip_type_of(trip, meta)
            if status_key == "draft":
                effective = "draft"
            elif status_key in _DASHBOARD_DEACTIVATED_TRIP_STATUSES:
                effective = "archived"
            else:
                effective = _DASHBOARD_TRIP_TYPE_TO_STATUS.get(trip_type, "upcoming")
            trip_info[trip.id] = {
                "kind": "tour" if str(meta.get("tripType") or "").strip().lower() == "tour" else "trip",
                "status": effective,
                "trip_type": trip_type,
            }

        # Active trips: the Trips page's "Active" (Open) tab — a dated trip that
        # is neither draft nor deactivated, tour-type products excluded.
        active_trips = sum(
            1 for info in trip_info.values()
            if info["kind"] != "tour" and info["status"] == "active"
        )

        bookings = AnalyticsService._dashboard_bookings(db, now, trip_info)
        revenue = AnalyticsService._dashboard_revenue(db, now)
        destinations = AnalyticsService._dashboard_destinations(db)

        eur = next((r for r in revenue if r["currency"] == "EUR"), None)
        result = {
            **bookings,
            # Legacy keys: total_revenue sums every currency (kept for the
            # Reports page); the dashboard uses revenue_by_currency.
            "total_revenue": round(sum(r["total"] for r in revenue), 2),
            "total_revenue_eur": eur["total"] if eur else 0.0,
            "revenue_currency": revenue[0]["currency"] if revenue else None,
            "revenue_by_currency": revenue,
            "total_contacts": db.query(models.Contact).count(),
            "total_tours": db.query(models.Tour).count(),
            "total_trips": len(trips),
            "active_trips": active_trips,
            **destinations,
            "upcoming_departures": AnalyticsService._dashboard_upcoming_departures(
                trips, trip_info, today_start
            ),
            "recent_transactions": AnalyticsService._dashboard_recent_transactions(db),
            "generated_at": now,
        }
        return result

    @staticmethod
    def _dashboard_bookings(db: Session, now: datetime, trip_info: dict) -> dict:
        """Regular + MOT booking counts and the status distribution.

        Regular: CONFIRMED is "scheduled" while its departure is ahead (or has
        no departure) and "completed" once it has passed; COMPLETED is
        completed. MOT: cancelled or declined → cancelled; paid (deposit or
        full) and approved by an operator → scheduled/completed by start date;
        anything else (reserved, awaiting payment or approval) → pending.
        Legacy MOT drafts (never checked out) are not bookings."""
        dist = {"scheduled": 0, "completed": 0, "pending": 0, "cancelled": 0}
        confirmed = 0
        trip_bookings = 0
        tour_bookings = 0

        rows = (
            db.query(models.Booking.status, models.Tour.departure_date, models.Tour.trip_id)
            .outerjoin(models.Tour, models.Booking.tour_id == models.Tour.id)
            .all()
        )
        for status_value, departure, trip_id in rows:
            if (trip_info.get(trip_id) or {}).get("kind") == "tour":
                tour_bookings += 1
            else:
                trip_bookings += 1
            st = str(getattr(status_value, "value", status_value) or "").lower()
            if st == "cancelled":
                dist["cancelled"] += 1
            elif st == "completed":
                dist["completed"] += 1
            elif st == "confirmed":
                confirmed += 1
                dep = _dashboard_aware(departure)
                dist["completed" if dep and dep < now else "scheduled"] += 1
            else:
                dist["pending"] += 1

        mot_rows = (
            db.query(models.MOTBooking.status, models.MOTBooking.approval_status, models.MOTBooking.start_date)
            .filter(
                (models.MOTBooking.status.is_(None))
                | (models.MOTBooking.status != models.MOTBookingStatus.DRAFT)
            )
            .all()
        )
        for status_value, approval, start in mot_rows:
            st = str(getattr(status_value, "value", status_value) or "").upper()
            approval = str(approval or "").lower()
            if st == "CANCELLED" or approval == "declined":
                dist["cancelled"] += 1
            elif st in ("PAID_DEPOSIT", "FULLY_PAID") and approval == "approved":
                confirmed += 1
                start = _dashboard_aware(start)
                dist["completed" if start and start < now else "scheduled"] += 1
            else:
                dist["pending"] += 1

        regular = len(rows)
        mot = len(mot_rows)
        return {
            "total_bookings": regular + mot,
            "regular_bookings": regular,
            "mot_bookings": mot,
            "trip_bookings": trip_bookings,
            "tour_bookings": tour_bookings,
            "confirmed_bookings": confirmed,
            "scheduled_bookings": dist["scheduled"],
            "completed_bookings": dist["completed"],
            "pending_bookings": dist["pending"],
            "cancelled_bookings": dist["cancelled"],
        }

    @staticmethod
    def _dashboard_revenue(db: Session, now: datetime) -> list:
        """Money received per currency, largest first: total (net of refunds),
        gross, refunded, this calendar month and today (UTC, by paid_at)."""
        from sqlalchemy import case
        from .crud import PAID_STATUSES

        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        month_start = today_start.replace(day=1)
        buckets = {}

        def add(currency, count, gross, refunded, month, today):
            b = buckets.setdefault(_dashboard_currency(currency), {
                "count": 0, "gross": 0.0, "refunded": 0.0, "this_month": 0.0, "today": 0.0,
            })
            b["count"] += int(count or 0)
            b["gross"] += float(gross or 0)
            b["refunded"] += float(refunded or 0)
            b["this_month"] += float(month or 0)
            b["today"] += float(today or 0)

        P = models.Payment
        paid_on = func.coalesce(P.paid_at, P.created_at)
        net = func.coalesce(P.amount, 0) - func.coalesce(P.refunded_amount, 0)
        for row in (
            db.query(
                P.currency,
                func.count(P.id),
                func.sum(func.coalesce(P.amount, 0)),
                func.sum(func.coalesce(P.refunded_amount, 0)),
                func.sum(case((paid_on >= month_start, net), else_=0)),
                func.sum(case((paid_on >= today_start, net), else_=0)),
            )
            .filter(P.status.in_(PAID_STATUSES))
            .group_by(P.currency)
            .all()
        ):
            add(row[0], row[1], row[2], row[3], row[4], row[5])

        S = models.MOTPaymentSchedule
        amount = func.coalesce(S.amount, 0)
        for row in (
            db.query(
                S.currency,
                func.count(S.id),
                func.sum(amount),
                func.sum(case((S.paid_at >= month_start, amount), else_=0)),
                func.sum(case((S.paid_at >= today_start, amount), else_=0)),
            )
            .filter(S.status == models.MOTScheduleStatus.PAID)
            .group_by(S.currency)
            .all()
        ):
            add(row[0], row[1], row[2], 0, row[3], row[4])

        out = []
        for currency, b in buckets.items():
            out.append({
                "currency": currency,
                "total": round(b["gross"] - b["refunded"], 2),
                "gross": round(b["gross"], 2),
                "refunded": round(b["refunded"], 2),
                "this_month": round(b["this_month"], 2),
                "today": round(b["today"], 2),
                "count": b["count"],
            })
        out.sort(key=lambda r: (-r["total"], r["currency"]))
        return out

    @staticmethod
    def _dashboard_destinations(db: Session) -> dict:
        # destination_type is "tours", "trips" or "both" (NULL = the column
        # default, "tours"); a "both" destination counts on each side.
        types = [str(t or "tours").strip().lower() for (t,) in db.query(models.Destination.destination_type).all()]
        return {
            "total_destinations": len(types),
            "tour_destinations": sum(1 for t in types if t in ("tours", "both")),
            "trip_destinations": sum(1 for t in types if t in ("trips", "both")),
        }

    @staticmethod
    def _dashboard_upcoming_departures(trips: list, trip_info: dict, today_start: datetime, limit: int = 5) -> list:
        """Departures from today on, soonest first: each non-cancelled
        departure (Tour row) of a trip that is not deactivated, plus dated
        trips with no upcoming departure row. Catalogue trips have no dates."""
        rows = []
        for trip in trips:
            info = trip_info.get(trip.id) or {}
            if info.get("status") == "archived":
                continue
            has_departure = False
            for tour in trip.tours or []:
                departure = _dashboard_aware(tour.departure_date)
                tour_status = str(tour.status or "scheduled").strip().lower()
                if not departure or tour_status == "cancelled" or departure < today_start:
                    continue
                has_departure = True
                rows.append({
                    "kind": "departure",
                    "tour_id": tour.id,
                    "trip_id": trip.id,
                    "title": trip.title,
                    "destination": trip.destination,
                    "cover_image": trip.cover_image,
                    "departure_date": departure.isoformat(),
                    "return_date": _dashboard_iso(tour.return_date),
                    "status": tour_status,
                    "trip_status": info.get("status"),
                    "booked": tour.booked_slots or 0,
                    "capacity": tour.available_slots,
                })
            start = _dashboard_aware(trip.start_date)
            if has_departure or not start or start < today_start or info.get("trip_type") == "catalogue":
                continue
            rows.append({
                "kind": "trip",
                "tour_id": None,
                "trip_id": trip.id,
                "title": trip.title,
                "destination": trip.destination,
                "cover_image": trip.cover_image,
                "departure_date": start.isoformat(),
                "return_date": _dashboard_iso(trip.end_date),
                "status": None,
                "trip_status": info.get("status"),
                "booked": None,
                "capacity": None,
            })
        # All values are UTC ISO strings, so they sort chronologically.
        rows.sort(key=lambda r: r["departure_date"])
        return rows[:limit]

    @staticmethod
    def _dashboard_recent_transactions(db: Session, limit: int = 5) -> list:
        """The latest money received (paid payments and paid MOT instalments),
        newest first, with the customer and the product paid for."""
        from sqlalchemy.orm import joinedload, selectinload
        from .crud import PAID_STATUSES

        P = models.Payment
        payments = (
            db.query(P)
            .options(
                joinedload(P.booking).options(
                    joinedload(models.Booking.tour).joinedload(models.Tour.trip),
                    joinedload(models.Booking.customer),
                    selectinload(models.Booking.participants),
                )
            )
            .filter(P.status.in_(PAID_STATUSES))
            .order_by(func.coalesce(P.paid_at, P.created_at).desc().nullslast())
            .limit(limit)
            .all()
        )
        link_ids = [p.payment_link_id for p in payments if p.payment_link_id]
        links = {
            link.id: link
            for link in (
                db.query(models.PaymentLink).filter(models.PaymentLink.id.in_(link_ids)).all() if link_ids else []
            )
        }

        items = []
        for p in payments:
            base = PaymentAdminView._base(p)
            link = links.get(p.payment_link_id) if p.payment_link_id else None
            product = base["trip_title"] or (
                (link.description or link.tour_reference or None) if link else None
            )
            items.append({
                "id": p.id,
                "source": "payment",
                "customer_name": base["customer_name"] or (link.client_name if link else None),
                "customer_email": base["customer_email"] or (link.client_email if link else None),
                "product": product,
                "product_kind": base["booking_kind"] or ("payment_link" if link else None),
                "amount": round(float(p.amount or 0), 2),
                "refunded_amount": round(float(p.refunded_amount or 0), 2),
                "currency": _dashboard_currency(p.currency),
                "method": p.method or None,
                "status": p.status,
                "paid_at": _dashboard_iso(p.paid_at or p.created_at),
            })

        S = models.MOTPaymentSchedule
        instalments = (
            db.query(S)
            .options(joinedload(S.mot_booking).joinedload(models.MOTBooking.config))
            .filter(S.status == models.MOTScheduleStatus.PAID, S.paid_at.isnot(None))
            .order_by(S.paid_at.desc())
            .limit(limit)
            .all()
        )
        for s in instalments:
            booking = s.mot_booking
            config = booking.config if booking else None
            items.append({
                "id": s.id,
                "source": "mot",
                "customer_name": booking.customer_name if booking else None,
                "customer_email": booking.customer_email if booking else None,
                "product": config.title if config else None,
                "product_kind": "mot",
                "amount": round(float(s.amount or 0), 2),
                "refunded_amount": 0.0,
                "currency": _dashboard_currency(s.currency or (booking.currency if booking else None)),
                "method": (booking.payment_provider if booking else None) or None,
                "status": "paid",
                "paid_at": _dashboard_iso(s.paid_at),
            })

        # paid_at values are UTC ISO strings, so they sort chronologically.
        items.sort(key=lambda i: i["paid_at"] or "", reverse=True)
        return items[:limit]

    @staticmethod
    def get_revenue_stats(db: Session) -> dict:
        from sqlalchemy import func as sqlfunc

        total = db.query(sqlfunc.coalesce(sqlfunc.sum(models.Payment.amount), 0)).filter(
            models.Payment.status == "completed"
        ).scalar()
        stripe_total = db.query(sqlfunc.coalesce(sqlfunc.sum(models.Payment.amount), 0)).filter(
            models.Payment.status == "completed",
            models.Payment.method == "stripe",
        ).scalar()
        paypal_total = db.query(sqlfunc.coalesce(sqlfunc.sum(models.Payment.amount), 0)).filter(
            models.Payment.status == "completed",
            models.Payment.method == "paypal",
        ).scalar()
        count = db.query(models.Payment).filter(models.Payment.status == "completed").count()

        eur_completed = models.Payment.status == "completed", models.Payment.currency == "EUR"
        total_eur = db.query(sqlfunc.coalesce(sqlfunc.sum(models.Payment.amount), 0)).filter(*eur_completed).scalar()

        now = datetime.utcnow()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        year_start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)

        daily_eur = db.query(sqlfunc.coalesce(sqlfunc.sum(models.Payment.amount), 0)).filter(
            *eur_completed, models.Payment.created_at >= today_start
        ).scalar()
        monthly_eur = db.query(sqlfunc.coalesce(sqlfunc.sum(models.Payment.amount), 0)).filter(
            *eur_completed, models.Payment.created_at >= month_start
        ).scalar()
        yearly_eur = db.query(sqlfunc.coalesce(sqlfunc.sum(models.Payment.amount), 0)).filter(
            *eur_completed, models.Payment.created_at >= year_start
        ).scalar()

        # Last 6 calendar months, aggregated in the DB (not sliced from a fetched page),
        # keyed by year-month so amounts from different years never collide in the same bucket.
        month_starts = []
        cursor = month_start
        for _ in range(6):
            month_starts.append(cursor)
            prev_month = cursor.month - 1 or 12
            prev_year = cursor.year - 1 if cursor.month == 1 else cursor.year
            cursor = cursor.replace(year=prev_year, month=prev_month)
        month_starts.reverse()

        monthly_series = []
        for i, bucket_start in enumerate(month_starts):
            next_month = bucket_start.month + 1 if bucket_start.month < 12 else 1
            next_year = bucket_start.year + 1 if bucket_start.month == 12 else bucket_start.year
            bucket_end = bucket_start.replace(year=next_year, month=next_month)
            bucket_total = db.query(sqlfunc.coalesce(sqlfunc.sum(models.Payment.amount), 0)).filter(
                *eur_completed,
                models.Payment.created_at >= bucket_start,
                models.Payment.created_at < bucket_end,
            ).scalar()
            monthly_series.append({
                "month": bucket_start.strftime("%Y-%m"),
                "label": bucket_start.strftime("%b"),
                "total": float(bucket_total),
            })

        return {
            "period": "all_time",
            "total": float(total),
            "stripe_total": float(stripe_total),
            "paypal_total": float(paypal_total),
            "payment_count": count,
            "total_eur": float(total_eur),
            "daily_eur": float(daily_eur),
            "monthly_eur": float(monthly_eur),
            "yearly_eur": float(yearly_eur),
            "monthly_series": monthly_series,
        }

    @staticmethod
    def get_booking_stats(db: Session) -> dict:
        return {
            "total": db.query(models.Booking).count(),
            "confirmed": db.query(models.Booking).filter(models.Booking.status == models.BookingStatus.CONFIRMED).count(),
            "pending": db.query(models.Booking).filter(models.Booking.status == models.BookingStatus.PENDING).count(),
            "cancelled": db.query(models.Booking).filter(models.Booking.status == models.BookingStatus.CANCELLED).count(),
            "completed": db.query(models.Booking).filter(models.Booking.status == models.BookingStatus.COMPLETED).count(),
        }

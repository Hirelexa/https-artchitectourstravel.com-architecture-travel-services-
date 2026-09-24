import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, List
from sqlalchemy.orm import Session
from sqlalchemy import text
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
        db: Session, contact_id: str, body: str, created_by: str
    ) -> models.Note:
        if not ContactCRUD.get_by_id(db, contact_id):
            raise HTTPException(status_code=404, detail="Contact not found")
        note = NoteCRUD.create(db, contact_id=contact_id, body=body, created_by=created_by)
        ActivityLogCRUD.create(db, contact_id, "note_added", "Note added")
        return note

    @staticmethod
    def add_task(
        db: Session, contact_id: str, data: schemas.CRMTaskCreate
    ) -> models.CRMTask:
        if not ContactCRUD.get_by_id(db, contact_id):
            raise HTTPException(status_code=404, detail="Contact not found")
        task_data = data.model_dump()
        return CRMTaskCRUD.create(db, contact_id, task_data)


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
        trip = TripCRUD.create(db, data)
        TripService._sync_departure_from_dates(db, trip)
        return trip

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
        if not trip.start_date:
            return
        has_tours = db.query(models.Tour.id).filter(models.Tour.trip_id == trip.id).first()
        if has_tours:
            return
        TourCRUD.create(db, {
            "trip_id": trip.id,
            "departure_date": trip.start_date,
            "return_date": trip.end_date or trip.start_date,
            "available_slots": trip.max_pax or 10,
            "status": "scheduled",
        })

    @staticmethod
    def update_trip(db: Session, trip: models.Trip, data: dict) -> models.Trip:
        trip = TripCRUD.update(db, trip, data)
        TripService._sync_departure_from_dates(db, trip)
        return trip

    @staticmethod
    def publish_trip(db: Session, trip_id: str) -> tuple[models.Trip, bool]:
        """Returns (trip, should_notify_subscribers). Notification is intentionally
        NOT sent here — the caller (FastAPI route) schedules it as a background task
        so publishing responds immediately instead of waiting on outbound email."""
        trip = TripCRUD.get_by_id(db, trip_id)
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found")
        was_public = _is_public_trip(trip, _parse_trip_metadata(trip))
        trip = TripCRUD.update(db, trip, {"status": models.TripStatus.UPCOMING})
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
                        EmailService.send_payment_receipt(db, payment.id)
                        EmailService.send_invoice(db, booking.id)
                    except Exception as email_err:
                        logger.warning("Error sending receipt email: %s", email_err)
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

                payments = []
                if intent_id:
                    p = PaymentCRUD.get_by_stripe_intent_id(db, intent_id)
                    if p:
                        payments.append(p)
                if not payments and booking_id:
                    payments = PaymentCRUD.get_by_booking(db, booking_id)

                for payment in payments:
                    PaymentCRUD.update_status(db, payment, "completed", provider_ref=intent_id)
                    if receipt_url:
                        payment.receipt_url = receipt_url
                    if intent_id:
                        payment.stripe_payment_intent_id = intent_id
                    db.commit()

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
                            EmailService.send_payment_receipt(db, payment.id)
                            EmailService.send_invoice(db, booking.id)
                        except Exception as email_err:
                            logger.warning("Error sending receipt email: %s", email_err)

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
            # itself reports the capture as COMPLETED.
            if payment and result.get("status") == "COMPLETED":
                if result.get("capture_id"):
                    payment.provider_ref = result["capture_id"]
                PaymentCRUD.update_status(db, payment, "completed")
                booking = BookingCRUD.get_by_id(db, payment.booking_id)
                if booking:
                    BookingCRUD.update_status(db, booking, models.BookingStatus.CONFIRMED)
                    EmailService.send_payment_receipt(db, payment.id)
                    EmailService.send_invoice(db, booking.id)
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
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))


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
    def _booking_trip_and_tour(db: Session, booking: models.Booking):
        tour = db.query(models.Tour).filter(models.Tour.id == booking.tour_id).first()
        trip = db.query(models.Trip).filter(models.Trip.id == tour.trip_id).first() if tour else None
        return trip, tour

    @staticmethod
    def send_booking_confirmation(db: Session, booking_id: str):
        """Fires right after a booking record is created (admin/portal flow, before
        payment). Deliberately omits the payment-summary card — see
        send_payment_receipt for the post-payment version with amount/transaction ID."""
        from .email_templates import booking_confirmation_email

        booking = BookingCRUD.get_by_id(db, booking_id)
        if not booking:
            return
        user = UserCRUD.get_by_id(db, booking.customer_id)
        if not user:
            return
        trip, tour = EmailService._booking_trip_and_tour(db, booking)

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
            amount_paid=0.0,
            currency="EUR",
            payment_method="—",
            transaction_id=None,
            trip_url=f"{settings.TRIPS_SITE_URL}/trips/{trip.slug}" if trip and trip.slug else None,
        )
        # Booking-created (pre-payment) email doesn't need the payment card at all —
        # reuse of the confirmation layout above still gives duration/dates/travelers,
        # which is what matters at this stage.
        EmailService._send(user.email, "Booking received — " + subject.split("—", 1)[-1].strip(), html)

    @staticmethod
    def send_payment_receipt(db: Session, payment_id: str):
        """The 'Booking Confirmation Email (Payment Successful)' — fired once a
        Stripe/PayPal payment actually completes."""
        from .email_templates import booking_confirmation_email

        payment = PaymentCRUD.get_by_id(db, payment_id)
        if not payment:
            return
        booking = BookingCRUD.get_by_id(db, payment.booking_id)
        if not booking:
            return
        user = UserCRUD.get_by_id(db, booking.customer_id)
        if not user:
            return
        trip, tour = EmailService._booking_trip_and_tour(db, booking)

        subject, html = booking_confirmation_email(
            customer_name=payment.customer_name or user.full_name or user.email,
            trip_name=(trip.title if trip else None) or "Your trip",
            destination=trip.destination if trip else "",
            departure_date=tour.departure_date if tour else None,
            return_date=tour.return_date if tour else None,
            duration_days=trip.duration_days if trip else None,
            travelers=len(booking.participants) or 1,
            meeting_point=None,
            hero_image=trip.cover_image if trip else None,
            booking_id=booking.id,
            amount_paid=payment.amount,
            currency=payment.currency or "EUR",
            payment_method=payment.method or "card",
            transaction_id=payment.stripe_payment_intent_id or payment.provider_ref,
            trip_url=f"{settings.TRIPS_SITE_URL}/trips/{trip.slug}" if trip and trip.slug else None,
        )
        EmailService._send(user.email, subject, html)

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
        EmailService._send(user.email, subject, html)

    @staticmethod
    def send_password_reset(db: Session, user_id: str, token: str):
        user = UserCRUD.get_by_id(db, user_id)
        if user:
            reset_url = f"{settings.FRONTEND_URL}/?token={token}"
            EmailService._send(user.email, "Password Reset", f"Reset your password: {reset_url}")

    @staticmethod
    def _new_trip_email(db: Session, trip: models.Trip) -> tuple[str, str]:
        from .email_templates import new_trip_email

        metadata = _parse_trip_metadata(trip)
        trip_name = trip.title or trip.destination or "a new trip"
        trip_url = f"{settings.TRIPS_SITE_URL}/trips/{trip.slug}"

        short_description = next(iter(_trip_description(trip, metadata)), "").strip()
        if len(short_description) > 220:
            short_description = short_description[:217].rsplit(" ", 1)[0] + "…"

        dates_line = _trip_dates(trip) or (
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
        if settings.PAYPAL_WEBHOOK_ID:
            from .integrations.paypal import PayPalClient
            try:
                verified = PayPalClient.verify_webhook_signature(headers or {}, raw_body or b"{}", settings.PAYPAL_WEBHOOK_ID)
            except Exception as e:
                logger.error("PayPal webhook signature verification failed: %s", str(e), exc_info=True)
                raise HTTPException(status_code=400, detail="Webhook signature verification failed")
            if not verified:
                raise HTTPException(status_code=400, detail="Invalid webhook signature")
        else:
            logger.warning("PAYPAL_WEBHOOK_ID not configured — PayPal webhook signature is NOT being verified")

        event_type = payload.get("event_type", "")
        if event_type in ("PAYMENT.CAPTURE.COMPLETED", "CHECKOUT.ORDER.APPROVED"):
            resource = payload.get("resource", {})
            # For PAYMENT.CAPTURE.COMPLETED, resource.id is the CAPTURE id, not the
            # order id — the order id (which is what Payment.provider_ref holds
            # before capture) lives under supplementary_data.related_ids.order_id.
            # Using resource.id unconditionally as before meant these events never
            # matched an existing Payment row.
            capture_id = resource.get("id") if event_type == "PAYMENT.CAPTURE.COMPLETED" else None
            order_id = (
                resource.get("id") if event_type == "CHECKOUT.ORDER.APPROVED"
                else resource.get("supplementary_data", {}).get("related_ids", {}).get("order_id")
            )
            payment = None
            if capture_id:
                payment = db.query(models.Payment).filter(models.Payment.provider_ref == capture_id).first()
            if not payment and order_id:
                payment = db.query(models.Payment).filter(models.Payment.provider_ref == order_id).first()
            if payment:
                if capture_id and payment.provider_ref != capture_id:
                    payment.provider_ref = capture_id
                if payment.status != "completed":
                    PaymentCRUD.update_status(db, payment, "completed")
                    booking = BookingCRUD.get_by_id(db, payment.booking_id)
                    if booking:
                        BookingCRUD.update_status(db, booking, models.BookingStatus.CONFIRMED)
                        EmailService.send_payment_receipt(db, payment.id)
                        EmailService.send_invoice(db, booking.id)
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
class AnalyticsService:
    @staticmethod
    def get_dashboard_stats(db: Session) -> dict:
        from sqlalchemy import func as sqlfunc

        total_bookings = db.query(models.Booking).count()
        confirmed = db.query(models.Booking).filter(models.Booking.status == models.BookingStatus.CONFIRMED).count()
        pending = db.query(models.Booking).filter(models.Booking.status == models.BookingStatus.PENDING).count()
        cancelled = db.query(models.Booking).filter(models.Booking.status == models.BookingStatus.CANCELLED).count()
        stored_completed = db.query(models.Booking).filter(models.Booking.status == models.BookingStatus.COMPLETED).count()

        # Check tour form inquiries for additional tour bookings
        tour_inquiry_bookings = 0
        try:
            inquiries = db.execute(text("SELECT id, message, status FROM tours.inquiries")).fetchall()
            for i in inquiries:
                msg = str(i[1] or "")
                st = str(i[2] or "").lower()
                if "TOUR BOOKING DETAILS" in msg or "Booking ID:" in msg or "Payment Method:" in msg:
                    tour_inquiry_bookings += 1
                    if st == "confirmed":
                        confirmed += 1
                    elif st == "completed":
                        stored_completed += 1
                    elif st == "cancelled":
                        cancelled += 1
                    else:
                        pending += 1
        except Exception:
            pass

        total_bookings += tour_inquiry_bookings

        revenue_row = db.query(sqlfunc.coalesce(sqlfunc.sum(models.Payment.amount), 0)).filter(
            models.Payment.status == "completed"
        ).scalar()
        revenue_eur_row = db.query(sqlfunc.coalesce(sqlfunc.sum(models.Payment.amount), 0)).filter(
            models.Payment.status == "completed",
            models.Payment.currency == "EUR",
        ).scalar()

        # A CONFIRMED booking is "scheduled" while its tour's departure is still ahead,
        # and effectively "completed" once the departure date has passed.
        now = datetime.utcnow()
        confirmed_tour_join = db.query(models.Booking).join(
            models.Tour, models.Booking.tour_id == models.Tour.id
        ).filter(models.Booking.status == models.BookingStatus.CONFIRMED)
        scheduled = confirmed_tour_join.filter(
            (models.Tour.departure_date.is_(None)) | (models.Tour.departure_date >= now)
        ).count()
        confirmed_past_departure = confirmed_tour_join.filter(
            models.Tour.departure_date.isnot(None), models.Tour.departure_date < now
        ).count()
        completed = stored_completed + confirmed_past_departure

        from sqlalchemy.orm import joinedload

        now_aware = datetime.now(timezone.utc)
        non_draft_trips = db.query(models.Trip).options(joinedload(models.Trip.tours)).filter(
            models.Trip.status.notin_([
                models.TripStatus.DRAFT,
                models.TripStatus.ARCHIVED,
                models.TripStatus.CANCELLED,
            ])
        ).all()

        active_trips = 0
        for trip in non_draft_trips:
            start, end = trip.start_date, trip.end_date
            if not start:
                scheduled_tours = sorted(
                    (t for t in trip.tours if t.departure_date and t.status != "cancelled"),
                    key=lambda t: t.departure_date,
                )
                if scheduled_tours:
                    start = scheduled_tours[0].departure_date
                    end = scheduled_tours[0].return_date or start
            if not start:
                start, end = _resolve_trip_metadata_dates(trip)
            if not start:
                active_trips += 1
                continue
            end = end or start
            if end < now_aware:
                continue
            is_ongoing = start <= now_aware <= end
            is_this_month = start.year == now_aware.year and start.month == now_aware.month
            if is_ongoing or is_this_month or start > now_aware:
                active_trips += 1

        total_destinations = db.query(models.Destination).count()
        tour_destinations = db.query(models.Destination).filter(
            models.Destination.destination_type == "tours"
        ).count()
        trip_destinations = total_destinations - tour_destinations

        # Trip bookings vs Tour bookings
        trip_bookings = db.query(models.Booking).join(
            models.Tour, models.Booking.tour_id == models.Tour.id
        ).filter(
            models.Tour.trip_id.isnot(None)
        ).count()
        tour_bookings = total_bookings - trip_bookings

        return {
            "total_bookings": total_bookings,
            "confirmed_bookings": confirmed,
            "pending_bookings": pending,
            "cancelled_bookings": cancelled,
            "completed_bookings": completed,
            "scheduled_bookings": scheduled,
            "total_revenue": float(revenue_row),
            "total_revenue_eur": float(revenue_eur_row),
            "total_contacts": db.query(models.Contact).count(),
            "total_tours": db.query(models.Tour).count(),
            "total_trips": db.query(models.Trip).count(),
            "active_trips": active_trips,
            "total_destinations": total_destinations,
            "trip_destinations": trip_destinations,
            "tour_destinations": tour_destinations,
            "trip_bookings": trip_bookings,
            "tour_bookings": tour_bookings,
        }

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

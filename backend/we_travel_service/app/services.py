import logging
from datetime import datetime, timedelta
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
        return UserCRUD.create(
            db,
            email=data.email,
            hashed_password=hash_password(data.password),
            role=models.UserRole.CUSTOMER,
            full_name=data.full_name,
        )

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
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "trip"


class TripService:
    @staticmethod
    def create_trip(db: Session, data: schemas.TripCreate) -> models.Trip:
        if not data.slug:
            data = data.model_copy(update={"slug": TripService._unique_slug(db, _slugify(data.title))})
        return TripCRUD.create(db, data)

    @staticmethod
    def _unique_slug(db: Session, base: str) -> str:
        slug = base
        n = 2
        while db.query(models.Trip).filter(models.Trip.slug == slug).first():
            slug = f"{base}-{n}"
            n += 1
        return slug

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
        TourCRUD.update(db, tour, {"booked_slots": tour.booked_slots + 1})
        invoice_number = f"INV-{booking.id[:8].upper()}"
        InvoiceCRUD.create(db, booking.id, invoice_number)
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
            TourCRUD.update(db, tour, {"booked_slots": max(0, tour.booked_slots - 1)})
        return BookingCRUD.update_status(db, booking, models.BookingStatus.CANCELLED)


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
                    try:
                        EmailService.send_payment_receipt(db, payment.id)
                        EmailService.send_invoice(db, booking.id)
                    except Exception as email_err:
                        logger.warning("Error sending receipt email: %s", email_err)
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
            from .integrations.paypal import PayPalClient
            result = PayPalClient.capture_order(order_id)
            payment = (
                db.query(models.Payment)
                .filter(models.Payment.provider_ref == order_id)
                .first()
            )
            if payment:
                PaymentCRUD.update_status(db, payment, "completed")
                booking = BookingCRUD.get_by_id(db, payment.booking_id)
                if booking:
                    BookingCRUD.update_status(db, booking, models.BookingStatus.CONFIRMED)
                    EmailService.send_payment_receipt(db, payment.id)
                    EmailService.send_invoice(db, booking.id)
            return result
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
                from .integrations.smtp import SMTPClient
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
    def send_booking_confirmation(db: Session, booking_id: str):
        booking = BookingCRUD.get_by_id(db, booking_id)
        if not booking:
            return
        user = UserCRUD.get_by_id(db, booking.customer_id)
        if user:
            EmailService._send(
                user.email,
                "Booking Confirmation",
                f"Your booking {booking_id} is confirmed. Total: {booking.total_price}",
            )

    @staticmethod
    def send_payment_receipt(db: Session, payment_id: str):
        payment = PaymentCRUD.get_by_id(db, payment_id)
        if not payment:
            return
        booking = BookingCRUD.get_by_id(db, payment.booking_id)
        if booking:
            user = UserCRUD.get_by_id(db, booking.customer_id)
            if user:
                EmailService._send(
                    user.email,
                    "Payment Receipt",
                    f"Payment of {payment.amount} {payment.currency} received.",
                )

    @staticmethod
    def send_invoice(db: Session, booking_id: str):
        invoice = InvoiceCRUD.get_by_booking(db, booking_id)
        if not invoice:
            return
        booking = BookingCRUD.get_by_id(db, invoice.booking_id)
        if booking:
            user = UserCRUD.get_by_id(db, booking.customer_id)
            if user:
                EmailService._send(
                    user.email,
                    f"Invoice {invoice.number}",
                    f"Your invoice {invoice.number} is ready.",
                )

    @staticmethod
    def send_password_reset(db: Session, user_id: str, token: str):
        user = UserCRUD.get_by_id(db, user_id)
        if user:
            reset_url = f"{settings.FRONTEND_URL}/?token={token}"
            EmailService._send(user.email, "Password Reset", f"Reset your password: {reset_url}")

    @staticmethod
    def _trip_card_html(card_trip: models.Trip) -> str:
        """One cell of the 2-up 'more trips' grid — table-based so it actually
        renders as a grid in Outlook/Gmail/Apple Mail, not just modern browsers."""
        metadata = _parse_trip_metadata(card_trip)
        image = card_trip.cover_image or next(iter(metadata.get("gallery") or []), None)
        name = card_trip.title or card_trip.destination or "Trip"
        teaser = next(iter(_trip_description(card_trip, metadata)), "")
        if len(teaser) > 70:
            teaser = teaser[:67].rsplit(" ", 1)[0] + "…"
        price = _trip_price(card_trip, metadata)
        url = f"{settings.TRIPS_SITE_URL}/trips/{card_trip.slug}"

        image_html = (
            f'<img src="{image}" width="220" alt="{name}" style="width:100%; max-width:220px; height:120px; object-fit:cover; display:block; border-radius:8px;">'
            if image and str(image).startswith("http")
            else f'<div style="width:100%; max-width:220px; height:120px; border-radius:8px; background:#E5E7EB;"></div>'
        )

        return f"""
        <td width="50%" valign="top" style="padding: 0 8px 24px;">
          <a href="{url}" style="text-decoration:none; color:inherit;">
            {image_html}
            <div style="font-size:0.95rem; font-weight:700; color:#1F2937; margin-top:10px;">{name}</div>
            {f'<div style="font-size:0.8rem; color:#6B7280; margin-top:4px; line-height:1.4;">{teaser}</div>' if teaser else ''}
            <div style="font-size:0.78rem; color:#0EA5B7; font-weight:700; margin-top:6px;">{price + ' · ' if price else ''}View trip →</div>
          </a>
        </td>
        """

    @staticmethod
    def _new_trip_email(db: Session, trip: models.Trip) -> tuple[str, str]:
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
        has_hero = bool(hero_image and str(hero_image).startswith("http"))

        price_badge = (
            f'<span style="background:#0EA5B7; color:#fff; font-size:0.72rem; font-weight:800; padding:6px 12px; border-radius:999px; display:inline-block;">{price}</span>'
            if price else ""
        )

        # Table `background` attribute (old-school HTML, honored by Outlook) plus a CSS
        # background-image (honored by Gmail/Apple Mail) — the two together cover the
        # email clients that matter without needing a VML fallback.
        hero_html = f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" background="{hero_image}"
          style="background-image:url('{hero_image}'); background-size:cover; background-position:center; border-radius:12px; height:260px;">
          <tr><td style="padding:16px; text-align:right;">{price_badge}</td></tr>
          <tr><td valign="bottom" style="padding:0;">
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:rgba(17,24,39,0.55); border-radius:0 0 12px 12px;">
              <tr><td style="padding:16px 20px;">
                <div style="font-size:0.68rem; font-weight:700; letter-spacing:0.1em; color:#fff; text-transform:uppercase; opacity:0.9;">New trip</div>
                <div style="font-size:1.5rem; font-weight:800; color:#fff; line-height:1.2;">{trip_name}</div>
              </td></tr>
            </table>
          </td></tr>
        </table>
        """ if has_hero else ""

        # A handful of other live trips to feature underneath, mirroring how
        # marketing "new arrival" emails cross-sell related listings.
        other_trips = (
            db.query(models.Trip)
            .filter(models.Trip.id != trip.id, models.Trip.status != models.TripStatus.DRAFT, models.Trip.slug.isnot(None))
            .order_by(models.Trip.created_at.desc())
            .limit(8)
            .all()
        )
        other_trips = [t for t in other_trips if _is_public_trip(t, _parse_trip_metadata(t))][:4]

        if other_trips:
            rows_html = ""
            for i in range(0, len(other_trips), 2):
                pair = other_trips[i:i + 2]
                cells = "".join(EmailService._trip_card_html(t) for t in pair)
                if len(pair) == 1:
                    cells += '<td width="50%">&nbsp;</td>'
                rows_html += f'<tr>{cells}</tr>'
            more_trips_section = f"""
            <tr><td style="padding: 8px 24px 0;">
              <div style="border-top:1px solid #E5E7EB; margin: 8px 0 24px;"></div>
              <div style="font-size:0.7rem; font-weight:700; letter-spacing:0.1em; color:#0EA5B7; text-transform:uppercase; margin-bottom:6px;">More trips</div>
              <div style="font-size:1.3rem; font-weight:800; color:#1F2937; margin-bottom:18px;">You might also like</div>
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>{rows_html}</tr></table>
            </td></tr>
            """
        else:
            more_trips_section = ""

        subject = f"New trip published: {trip_name}"
        body = f"""
        <div style="background:#F3F4F1; padding: 24px 12px; font-family: Arial, Helvetica, sans-serif;">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px; margin:0 auto; background:#fff; border-radius:16px; overflow:hidden;">
          <tr><td style="background:#1F2937; padding: 18px 24px;">
            <span style="color:#fff; font-size:1rem; font-weight:800; letter-spacing:0.05em;">🅰 ARTCHITECTOURS</span>
          </td></tr>
          <tr><td style="padding: 24px 24px 0;">
            {hero_html}
            {'' if has_hero else '<div style="font-size:0.7rem; font-weight:700; letter-spacing:0.1em; color:#0EA5B7; text-transform:uppercase; margin: 0 0 8px;">New trip</div>'}
            {'' if has_hero else f'<div style="font-size:1.6rem; font-weight:800; color:#1F2937; line-height:1.2; margin-bottom:12px;">{trip_name}</div>'}
            <div style="height:20px; line-height:20px;">&nbsp;</div>
            {f'<p style="margin: 0 0 16px; line-height: 1.6; color: #4B5563; font-size:0.9rem;">{short_description}</p>' if short_description else ''}
            <table role="presentation" cellpadding="0" cellspacing="0" style="margin-bottom:20px;"><tr>
              {f'<td style="padding-right:24px;"><div style="font-size:0.68rem; color:#9CA3AF; text-transform:uppercase; letter-spacing:0.05em;">Dates</div><div style="font-size:0.85rem; color:#1F2937; font-weight:700;">{dates_line}</div></td>' if dates_line else ''}
              {f'<td><div style="font-size:0.68rem; color:#9CA3AF; text-transform:uppercase; letter-spacing:0.05em;">Price</div><div style="font-size:0.85rem; color:#1F2937; font-weight:700;">{price}</div></td>' if price else ''}
            </tr></table>
            <a href="{trip_url}" style="background: #0EA5B7; color: #fff; padding: 13px 32px; border-radius: 8px; text-decoration: none; font-weight: 700; font-size:0.85rem; display: inline-block; margin-bottom: 8px;">View Trip</a>
          </td></tr>
          {more_trips_section}
          <tr><td style="background:#1F2937; padding: 20px 24px; margin-top: 16px;">
            <p style="margin:0 0 8px; font-size:0.72rem; color:#9CA3AF; line-height:1.6;">You're receiving this email because you subscribed to Artchitectours trip updates.</p>
            <p style="margin:0; font-size:0.72rem; color:#6B7280;">Artchitectours · Barcelona, Spain</p>
          </td></tr>
        </table>
        </div>
        """.strip()
        return subject, body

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
    def handle(db: Session, payload: dict) -> dict:
        event_type = payload.get("event_type", "")
        if event_type in ("PAYMENT.CAPTURE.COMPLETED", "CHECKOUT.ORDER.APPROVED"):
            resource = payload.get("resource", {})
            order_id = resource.get("id") or resource.get("supplementary_data", {}).get("related_ids", {}).get("order_id")
            if order_id:
                payment = (
                    db.query(models.Payment)
                    .filter(models.Payment.provider_ref == order_id)
                    .first()
                )
                if payment:
                    PaymentCRUD.update_status(db, payment, "completed")
                    booking = BookingCRUD.get_by_id(db, payment.booking_id)
                    if booking:
                        BookingCRUD.update_status(db, booking, models.BookingStatus.CONFIRMED)
                        EmailService.send_payment_receipt(db, payment.id)
                        EmailService.send_invoice(db, booking.id)
        return {"status": "processed", "event_type": event_type}


# ════════════════════════════════════════
#  REFUND SERVICE
# ════════════════════════════════════════
class RefundService:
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
        revenue_row = db.query(sqlfunc.coalesce(sqlfunc.sum(models.Payment.amount), 0)).filter(
            models.Payment.status == "completed"
        ).scalar()
        return {
            "total_bookings": total_bookings,
            "confirmed_bookings": confirmed,
            "pending_bookings": pending,
            "cancelled_bookings": cancelled,
            "total_revenue": float(revenue_row),
            "total_contacts": db.query(models.Contact).count(),
            "total_tours": db.query(models.Tour).count(),
            "total_trips": db.query(models.Trip).count(),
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
        return {
            "period": "all_time",
            "total": float(total),
            "stripe_total": float(stripe_total),
            "paypal_total": float(paypal_total),
            "payment_count": count,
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

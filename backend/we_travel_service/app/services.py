from datetime import datetime, timedelta
from typing import Optional, List
from sqlalchemy.orm import Session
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
    DestinationCRUD,
)
from .utils.security import (
    hash_password, verify_password, create_access_token, create_refresh_token, decode_token,
)
from .config import settings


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
    def publish_trip(db: Session, trip_id: str) -> models.Trip:
        trip = TripCRUD.get_by_id(db, trip_id)
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found")
        return TripCRUD.update(db, trip, {"status": models.TripStatus.UPCOMING})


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
        db: Session, booking_id: str, amount: float, currency: str = "usd"
    ) -> dict:
        if not settings.STRIPE_SECRET_KEY:
            raise HTTPException(status_code=503, detail="Stripe not configured")
        try:
            from .integrations.stripe import StripeClient
            result = StripeClient.create_payment_intent(
                amount_cents=int(amount * 100),
                currency=currency,
                metadata={"booking_id": booking_id},
            )
            PaymentCRUD.create(db, {
                "booking_id": booking_id,
                "amount": amount,
                "currency": currency.upper(),
                "method": "stripe",
                "status": "pending",
                "provider_ref": result["payment_intent_id"],
            })
            return result
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @staticmethod
    def handle_stripe_webhook(db: Session, payload: bytes, sig_header: str) -> dict:
        if not settings.STRIPE_SECRET_KEY:
            raise HTTPException(status_code=503, detail="Stripe not configured")
        try:
            from .integrations.stripe import StripeClient
            event = StripeClient.construct_webhook_event(payload, sig_header)
            if event["type"] == "payment_intent.succeeded":
                intent = event["data"]["object"]
                payments = (
                    db.query(models.Payment)
                    .filter(models.Payment.provider_ref == intent["id"])
                    .all()
                )
                for payment in payments:
                    PaymentCRUD.update_status(db, payment, "completed")
                    booking = BookingCRUD.get_by_id(db, payment.booking_id)
                    if booking:
                        BookingCRUD.update_status(db, booking, models.BookingStatus.CONFIRMED)
                        booking.deposit_paid = booking.total_price
                        booking.balance_due = 0.0
                        db.commit()
                        EmailService.send_payment_receipt(db, payment.id)
                        EmailService.send_invoice(db, booking.id)
            return {"status": "processed"}
        except Exception as e:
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
    def _send(to: str, subject: str, body: str):
        if not settings.BREVO_API_KEY:
            return
        try:
            from .integrations.brevo import BrevoClient
            BrevoClient.send_transactional(to=to, subject=subject, body=body)
        except Exception:
            pass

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
        db: Session, payment_id: str, amount: float, reason: Optional[str] = None
    ) -> dict:
        if not settings.STRIPE_SECRET_KEY:
            raise HTTPException(status_code=503, detail="Stripe not configured")
        payment = PaymentCRUD.get_by_id(db, payment_id)
        if not payment:
            raise HTTPException(status_code=404, detail="Payment not found")
        if payment.status != "completed":
            raise HTTPException(status_code=400, detail="Only completed payments can be refunded")
        try:
            from .integrations.stripe import StripeClient
            result = StripeClient.create_refund(
                payment_intent_id=payment.provider_ref,
                amount_cents=int(amount * 100),
            )
            refund = RefundCRUD.create(db, payment_id=payment.id, amount=amount, reason=reason)
            RefundCRUD.update_status(db, refund, result["status"])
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

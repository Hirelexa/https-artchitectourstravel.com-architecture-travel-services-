from typing import Optional


# ════════════════════════════════════════
#  EMAIL TASKS
# ════════════════════════════════════════
class EmailTasks:
    @staticmethod
    async def send_booking_confirmation(ctx, booking_id: str):
        from ..services import EmailService
        db = ctx.get("db")
        if db:
            EmailService.send_booking_confirmation(db, booking_id)

    @staticmethod
    async def send_invoice(ctx, booking_id: str):
        from ..services import EmailService
        db = ctx.get("db")
        if db:
            EmailService.send_invoice(db, booking_id)

    @staticmethod
    async def send_reminder(ctx, tour_id: str):
        pass


# ════════════════════════════════════════
#  INVOICE TASKS
# ════════════════════════════════════════
class InvoiceTasks:
    @staticmethod
    async def generate_pdf(ctx, booking_id: str):
        try:
            from reportlab.lib.pagesizes import letter
            from reportlab.pdfgen import canvas
            import io

            buffer = io.BytesIO()
            c = canvas.Canvas(buffer, pagesize=letter)
            c.drawString(100, 750, f"Invoice for Booking: {booking_id}")
            c.save()
            return buffer.getvalue()
        except ImportError:
            pass


# ════════════════════════════════════════
#  WEBHOOK TASKS
# ════════════════════════════════════════
class WebhookTasks:
    @staticmethod
    async def process_stripe_event(ctx, event_data: dict):
        from ..services import PaymentService
        db = ctx.get("db")
        if not db:
            return
        event_type = event_data.get("type")
        if event_type == "payment_intent.succeeded":
            intent = event_data["data"]["object"]
            provider_ref = intent.get("id")
            if provider_ref:
                from ..crud import PaymentCRUD, BookingCRUD
                from ..models import BookingStatus
                payments = db.query(__import__("app.models", fromlist=["Payment"]).Payment).filter_by(provider_ref=provider_ref).all()
                for payment in payments:
                    PaymentCRUD.update_status(db, payment, "completed")
                    booking = BookingCRUD.get_by_id(db, payment.booking_id)
                    if booking:
                        BookingCRUD.update_status(db, booking, BookingStatus.CONFIRMED)

    @staticmethod
    async def process_paypal_event(ctx, payload: dict):
        pass

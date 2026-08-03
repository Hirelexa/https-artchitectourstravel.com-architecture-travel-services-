import hashlib
import hmac
import json
import os
import time
import httpx
from sqlalchemy import text
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from .celery_app import celery
from backend.database import SessionLocal

# ─── Cross-service webhook mesh (realtime sync) ─────────────────────────────
# trip-service runs standalone on its own port; tours_service/we_travel_service
# only run mounted inside the combined root `main.py` app, at /tours and
# /we-travel respectively (see main.py app.mount(...) calls).
WEBHOOK_SHARED_SECRET = os.getenv("WEBHOOK_SHARED_SECRET", "dev-webhook-shared-secret-change-me")
TRIP_SERVICE_URL = os.getenv("TRIP_SERVICE_URL", "http://localhost:8007")
TOURS_SERVICE_URL = os.getenv("TOURS_SERVICE_URL", "http://localhost:8000/tours")
WE_TRAVEL_SERVICE_URL = os.getenv("WE_TRAVEL_SERVICE_URL", "http://localhost:8000/we-travel")

WEBHOOK_ENDPOINTS = {
    "trip": f"{TRIP_SERVICE_URL}/api/v1/trip/webhooks/incoming",
    "tours": f"{TOURS_SERVICE_URL}/webhooks/incoming",
    "we_travel": f"{WE_TRAVEL_SERVICE_URL}/webhooks/incoming",
}

MAX_WEBHOOK_ATTEMPTS = 10

@celery.task(name="tasks.generate_pdf_invoice_task")
def generate_pdf_invoice_task(booking_id: str):
    print(f"[Worker] Starting PDF Invoice generation task for Booking ID: {booking_id}")
    time.sleep(2) # Simulate slightly complex compilation

    db = SessionLocal()
    try:
        # Fetch invoice details using raw SQL to prevent importing models from other modules
        query = text("""
            SELECT id, invoice_number, subtotal, tax_amount, total, status 
            FROM booking.invoices 
            WHERE booking_id = :booking_id
        """)
        result = db.execute(query, {"booking_id": booking_id}).fetchone()
        
        if not result:
            print(f"[Worker] No invoice found for booking ID {booking_id}")
            return
            
        invoice_id, invoice_number, subtotal, tax_amount, total, status = result
        
        # Ensure target directories exist
        pdf_dir = "/app/invoices"
        os.makedirs(pdf_dir, exist_ok=True)
        pdf_path = os.path.join(pdf_dir, f"{invoice_number}.pdf")
        
        # Generate PDF using ReportLab
        c = canvas.Canvas(pdf_path, pagesize=letter)
        c.drawString(100, 750, "TRAVEL OPERATING SYSTEM")
        c.drawString(100, 730, "------------------------")
        c.drawString(100, 700, f"Invoice Number: {invoice_number}")
        c.drawString(100, 680, f"Booking Reference ID: {booking_id}")
        c.drawString(100, 660, f"Date Generated: {time.strftime('%Y-%m-%d %H:%M:%S')}")
        c.drawString(100, 620, f"Subtotal: ${subtotal:.2f}")
        c.drawString(100, 600, f"Tax Amount: ${tax_amount:.2f}")
        c.drawString(100, 580, f"Total Due: ${total:.2f}")
        c.drawString(100, 540, "Status: PAID (Thank you for your booking!)")
        c.save()
        
        print(f"[Worker] Invoice PDF successfully written to {pdf_path}")
        
        # Update database with pdf_url
        update_query = text("""
            UPDATE booking.invoices 
            SET pdf_url = :pdf_url, status = 'paid'
            WHERE id = :invoice_id
        """)
        db.execute(update_query, {"pdf_url": pdf_path, "invoice_id": invoice_id})
        db.commit()
        print(f"[Worker] Database updated with invoice pdf_url.")
        
    except Exception as e:
        db.rollback()
        print(f"[Worker] Error generating PDF invoice: {e}")
    finally:
        db.close()

@celery.task(name="tasks.sync_crm_to_brevo_task")
def sync_crm_to_brevo_task(customer_id: str):
    print(f"[Worker] Syncing Customer ID {customer_id} context data to Brevo...")
    time.sleep(1.5)
    print(f"[Worker] Sync completed successfully.")

@celery.task(name="tasks.send_transactional_email_task")
def send_transactional_email_task(recipient: str, subject: str, template_name: str, context: dict):
    print(f"[Worker] Dispatching transactional email via Brevo SMTP to: {recipient}")
    print(f"[Worker] Subject: {subject}")
    print(f"[Worker] Template: {template_name}")
    print(f"[Worker] Context parameters: {context}")
    time.sleep(1)
    print(f"[Worker] Email dispatched successfully.")


@celery.task(name="tasks.deliver_webhook_event", bind=True, max_retries=MAX_WEBHOOK_ATTEMPTS)
def deliver_webhook_event(self, source_service: str, outbox_id: str):
    """Delivers one `webhook_outbox` row to its target service's `/webhooks/incoming`.

    Uses raw SQL against `{source_service}.webhook_outbox` the same way
    `generate_pdf_invoice_task` reads `booking.invoices` above — trip/tours/we_travel
    are separate schemas in this one shared Postgres instance, so this worker (which
    already holds a cross-schema session via `backend.database.SessionLocal`) can
    read/write any of them without importing each service's ORM models.
    """
    db = SessionLocal()
    try:
        row = db.execute(
            text(f"""
                SELECT event_type, target_service, payload, attempts
                FROM {source_service}.webhook_outbox
                WHERE id = :id
            """),
            {"id": outbox_id},
        ).fetchone()

        if not row:
            print(f"[Worker] Webhook outbox row {outbox_id} not found in {source_service}.webhook_outbox")
            return

        event_type, target_service, payload, attempts = row
        endpoint = WEBHOOK_ENDPOINTS.get(target_service)
        if not endpoint:
            print(f"[Worker] Unknown target service '{target_service}' for outbox row {outbox_id}")
            return

        body = json.dumps(payload, default=str).encode("utf-8")
        signature = hmac.new(WEBHOOK_SHARED_SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()

        try:
            response = httpx.post(
                endpoint,
                content=body,
                headers={"Content-Type": "application/json", "X-Webhook-Signature": signature},
                timeout=10.0,
            )
            response.raise_for_status()
            db.execute(
                text(f"UPDATE {source_service}.webhook_outbox SET status = 'sent' WHERE id = :id"),
                {"id": outbox_id},
            )
            db.commit()
            print(f"[Worker] Delivered {event_type} ({outbox_id}) from {source_service} to {target_service}")
        except Exception as e:
            attempts = (attempts or 0) + 1
            error_msg = str(e)[:500]
            if attempts >= MAX_WEBHOOK_ATTEMPTS:
                db.execute(
                    text(f"""
                        UPDATE {source_service}.webhook_outbox
                        SET status = 'failed', attempts = :attempts, last_error = :error
                        WHERE id = :id
                    """),
                    {"attempts": attempts, "error": error_msg, "id": outbox_id},
                )
                db.commit()
                print(f"[Worker] Giving up on webhook {outbox_id} after {attempts} attempts: {error_msg}")
                return
            db.execute(
                text(f"""
                    UPDATE {source_service}.webhook_outbox
                    SET attempts = :attempts, last_error = :error
                    WHERE id = :id
                """),
                {"attempts": attempts, "error": error_msg, "id": outbox_id},
            )
            db.commit()
            backoff_seconds = min(30 * (2 ** attempts), 3600)
            print(f"[Worker] Webhook {outbox_id} delivery failed (attempt {attempts}): {error_msg}. Retrying in {backoff_seconds}s")
            raise self.retry(countdown=backoff_seconds, exc=e)
    finally:
        db.close()

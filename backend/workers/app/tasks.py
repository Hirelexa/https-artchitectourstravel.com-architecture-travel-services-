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


# ─── Native marketing platform: automations + campaigns (plan Step 12) ──────
# These wrap functions that live in backend/brevo_services/app — imported
# lazily inside each task (not at module top) so this worker module doesn't
# hard-depend on brevo_services being importable at Celery startup, matching
# the lazy cross-service import style used throughout this codebase.

@celery.task(name="tasks.execute_automation_run_task", bind=True, max_retries=5)
def execute_automation_run_task(self, run_id: str):
    """Runs (or resumes) one AutomationRun. Scheduled two ways: immediately
    via automation_bus.emit() when a trigger fires, and with an `eta` by
    automation_engine._schedule_resume() when a WAIT step needs to resume
    later — both call this same task."""
    from backend.brevo_services.app.automation_engine import execute_automation_run
    try:
        execute_automation_run(run_id)
    except Exception as e:
        # execute_automation_run already catches and records its own
        # failures on the AutomationRun row — a retry here is only for
        # infrastructure-level failures (e.g. a DB connection hiccup)
        # that happen outside that function's own try/except.
        raise self.retry(countdown=min(30 * (2 ** self.request.retries), 900), exc=e)


@celery.task(name="tasks.sweep_waiting_automation_runs")
def sweep_waiting_automation_runs():
    """Beat-scheduled backstop (every minute): re-enqueues any WAITING run
    whose next_run_at has passed but whose apply_async(eta=...) never fired
    (e.g. the broker restarted and lost it). Cheap and idempotent —
    execute_automation_run_task no-ops on a run that already advanced past
    where this snapshot found it, since it always reloads fresh state."""
    from datetime import datetime, timezone
    from backend.brevo_services.app.db_config import SessionLocal as BrevoSessionLocal
    from backend.brevo_services.app import models as brevo_models

    db = BrevoSessionLocal()
    try:
        due = db.query(brevo_models.AutomationRun).filter(
            brevo_models.AutomationRun.state == brevo_models.AutomationRunState.WAITING,
            brevo_models.AutomationRun.next_run_at <= datetime.now(timezone.utc),
        ).all()
        for run in due:
            execute_automation_run_task.delay(run.id)
        if due:
            print(f"[Worker] Beat sweep re-enqueued {len(due)} due automation run(s)")
    finally:
        db.close()


@celery.task(name="tasks.send_campaign_task")
def send_campaign_task(campaign_id: str):
    """Sends one campaign (status SENDING). Enqueued by /campaigns/{id}/send,
    /retry (only when a worker answered a ping — see
    brevo_services/app/task_dispatch.py) and the scheduled-campaign sweep
    below. send_campaign_emails reuses one SMTP connection per batch of
    messages with light throttling, and records an honest final status
    (sent / partial / failed + last_error)."""
    from backend.brevo_services.app.services import send_campaign_emails
    send_campaign_emails(campaign_id)


@celery.task(name="tasks.dispatch_scheduled_campaigns")
def dispatch_scheduled_campaigns():
    """Beat-scheduled (every minute): finds campaigns whose scheduled_at has
    passed and are still SCHEDULED, and actually sends them — before this,
    a scheduled campaign's send only ever happened if an admin manually
    called /send, regardless of scheduled_at."""
    from datetime import datetime, timezone
    from backend.brevo_services.app.db_config import SessionLocal as BrevoSessionLocal
    from backend.brevo_services.app import models as brevo_models
    from backend.brevo_services.app.task_dispatch import record_scheduler_heartbeat

    # Lets the admin UI show whether the scheduler (celery beat) is running.
    record_scheduler_heartbeat()
    db = BrevoSessionLocal()
    try:
        due = db.query(brevo_models.Campaign).filter(
            brevo_models.Campaign.status == brevo_models.CampaignStatus.SCHEDULED,
            brevo_models.Campaign.scheduled_at <= datetime.now(timezone.utc),
        ).all()
        for campaign in due:
            now = datetime.now(timezone.utc)
            campaign.status = brevo_models.CampaignStatus.SENDING
            campaign.send_started_at = now
            campaign.last_progress_at = now
            campaign.last_error = None
            db.commit()
            send_campaign_task.delay(campaign.id)
        if due:
            print(f"[Worker] Beat sweep dispatched {len(due)} scheduled campaign(s)")
    finally:
        db.close()


@celery.task(name="tasks.mot_payment_schedule_reminders")
def mot_payment_schedule_reminders():
    """Beat-scheduled (every 6h): for Make Your Own Trip bookings, mark staged
    payments DUE / OVERDUE as their due date approaches and email the customer."""
    from backend.we_travel_service.app.db_config import SessionLocal as WTSessionLocal
    from backend.we_travel_service.app import mot_service

    db = WTSessionLocal()
    try:
        result = mot_service.run_schedule_reminders(db)
        if result.get("processed"):
            print(f"[Worker] MOT reminders: {result}")
    finally:
        db.close()


@celery.task(name="tasks.scheduled_departure_and_payment_reminders")
def scheduled_departure_and_payment_reminders():
    """Beat-scheduled: sweeps 7-day pre-departure reminders and 7-day payment reminders."""
    from backend.we_travel_service.app.db_config import SessionLocal as WTSessionLocal
    from backend.we_travel_service.app.services import EmailService

    db = WTSessionLocal()
    try:
        result = EmailService.run_all_scheduled_reminders(db, target_days=7)
        print(f"[Worker] Scheduled reminders result: {result}")
    except Exception as e:
        print(f"[Worker] Error running scheduled reminders: {e}")
    finally:
        db.close()


@celery.task(name="tasks.trips_scheduled_jobs")
def trips_scheduled_jobs():
    """Beat-scheduled: Open trips -> PAST once their dates pass, participant
    task stage notifications (see we_travel_service/app/jobs.py)."""
    from backend.we_travel_service.app.jobs import mark_past_trips
    from backend.we_travel_service.app.db_config import SessionLocal as WTSessionLocal

    db = WTSessionLocal()
    try:
        result = {"mark_past_trips": mark_past_trips(db)}
        try:
            from backend.we_travel_service.app.participant_tasks import send_stage_unlock_notifications

            result["participant_task_notifications"] = send_stage_unlock_notifications(db)
        except Exception as e:  # noqa: BLE001
            db.rollback()
            result["participant_task_notifications"] = {"error": str(e)}
        print(f"[Worker] Trips scheduled jobs: {result}")
    finally:
        db.close()

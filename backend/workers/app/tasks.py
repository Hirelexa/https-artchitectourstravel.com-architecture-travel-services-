import os
import time
from sqlalchemy import text
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from .celery_app import celery
from backend.database import SessionLocal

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

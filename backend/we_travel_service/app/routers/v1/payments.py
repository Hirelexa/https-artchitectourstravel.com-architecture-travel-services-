from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from typing import List
from datetime import datetime
import io

from ...db_config import get_db
from ... import schemas
from ...crud import DiscountCRUD, PaymentCRUD
from ...services import PaymentService, RefundService, PDFService, PayPalWebhookService
from ...middleware.auth import get_current_user, require_admin
from ...models import User

router = APIRouter()


# ─── Payments list (admin) ───────────────────────────────
@router.get("", response_model=List[schemas.PaymentResponse])
def list_payments(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return PaymentCRUD.get_all(db, skip=skip, limit=limit)


@router.post("/manual", response_model=schemas.PaymentResponse, status_code=201)
def create_manual_payment(
    data: schemas.PaymentManualCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    payment = PaymentCRUD.create(db, data.model_dump())
    if payment.customer_email:
        try:
            from ...services import EmailService
            subject = f"Payment Receipt: {payment.currency} {payment.amount} received"
            body = f"""
            <html>
            <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6;">
              <h2 style="color: #22C55E;">Payment Received!</h2>
              <p>Hello,</p>
              <p>This email confirms we have received your payment. Thank you for booking with us!</p>
              <div style="background-color: #F9FAFB; border: 1px solid #E5E7EB; border-radius: 8px; padding: 20px; margin: 20px 0; max-width: 400px;">
                <p style="margin: 4px 0;"><strong>Payment ID:</strong> {payment.id}</p>
                <p style="margin: 4px 0;"><strong>Amount Paid:</strong> {payment.currency} {payment.amount:.2f}</p>
                <p style="margin: 4px 0;"><strong>Payment Method:</strong> {payment.method.upper()}</p>
                <p style="margin: 4px 0;"><strong>Status:</strong> {payment.status.upper()}</p>
                {f'<p style="margin: 4px 0;"><strong>Reference No:</strong> {payment.provider_ref}</p>' if payment.provider_ref else ''}
              </div>
              <p>Warm regards,<br/><strong>Artchitectours Travel Team</strong></p>
            </body>
            </html>
            """
            EmailService._send(to=payment.customer_email, subject=subject, body=body)
        except Exception as e:
            print(f"Failed to send payment receipt: {e}")
    return payment


# ─── Stripe ─────────────────────────────────────────────
@router.post("/stripe/create-intent")
def stripe_create_intent(
    data: schemas.StripeIntentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return PaymentService.create_stripe_intent(db, data.booking_id, data.amount, data.currency)


@router.post("/stripe/webhook")
async def stripe_webhook(request: Request, db: Session = Depends(get_db)):
    payload = await request.body()
    sig_header = request.headers.get("stripe-signature", "")
    return PaymentService.handle_stripe_webhook(db, payload, sig_header)


@router.post("/stripe/refund", response_model=schemas.RefundResponse)
def stripe_refund(
    data: schemas.StripeRefundRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return RefundService.create_stripe_refund(db, data.payment_id, data.amount, data.reason)


# ─── PayPal ─────────────────────────────────────────────
@router.post("/paypal/create-order")
def paypal_create_order(
    data: schemas.PayPalOrderRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return PaymentService.create_paypal_order(db, data.booking_id, data.amount, data.currency)


@router.post("/paypal/capture")
def paypal_capture(
    data: schemas.PayPalCaptureRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return PaymentService.capture_paypal_order(db, data.order_id)


@router.post("/paypal/webhook")
async def paypal_webhook(request: Request, db: Session = Depends(get_db)):
    payload = await request.json()
    return PayPalWebhookService.handle(db, payload)


# ─── Invoice PDF ─────────────────────────────────────────
@router.get("/invoices/{booking_id}/pdf")
def download_invoice_pdf(
    booking_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pdf_bytes = PDFService.generate_invoice_pdf(db, booking_id)
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=invoice-{booking_id[:8]}.pdf"},
    )


# ─── Discounts ───────────────────────────────────────────
@router.post("/discounts", response_model=schemas.DiscountResponse, status_code=201)
def create_discount(
    data: schemas.DiscountCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return DiscountCRUD.create(db, data.model_dump())


@router.post("/discounts/validate", response_model=schemas.DiscountResponse)
def validate_discount(
    data: schemas.DiscountValidate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    discount = DiscountCRUD.get_by_code(db, data.code)
    if not discount:
        raise HTTPException(status_code=404, detail="Discount code not found")
    if discount.expires_at:
        exp = discount.expires_at
        if exp.tzinfo is not None:
            exp = exp.replace(tzinfo=None)
        if exp < datetime.utcnow():
            raise HTTPException(status_code=400, detail="Discount code expired")
    if discount.max_uses and discount.used_count >= discount.max_uses:
        raise HTTPException(status_code=400, detail="Discount usage limit reached")
    return discount

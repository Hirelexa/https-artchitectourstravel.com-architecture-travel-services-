from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from typing import List, Optional
from datetime import datetime
import io

from ...db_config import get_db
from ... import schemas
from ... import models
from ...crud import DiscountCRUD, PaymentCRUD
from ...services import PaymentService, RefundService, PDFService, PayPalWebhookService, PaymentAdminView
from ...middleware.auth import get_current_user, require_admin
from ...models import User

router = APIRouter()


# ─── Payments list (admin) ───────────────────────────────
@router.get("", response_model=List[schemas.PaymentAdminResponse])
def list_payments(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return PaymentAdminView.list_view(db, skip=skip, limit=limit)


@router.get("/{payment_id}/details", response_model=schemas.PaymentDetailResponse)
def get_payment_details(
    payment_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return PaymentAdminView.detail_view(db, payment_id)


@router.post("/manual", response_model=schemas.PaymentResponse, status_code=201)
def create_manual_payment(
    data: schemas.PaymentManualCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    payload = data.model_dump()
    booking = None
    if data.booking_id:
        # Offline payment for a booking (platform tests 25/11 §3.2): it counts as
        # the deposit / balance, so the booking's participant-task stages unlock.
        booking = db.query(models.Booking).filter(models.Booking.id == data.booking_id).first()
        if booking is None:
            raise HTTPException(status_code=404, detail="Booking not found")
        if data.amount is None or data.amount <= 0:
            raise HTTPException(status_code=400, detail="Enter an amount greater than 0")
        customer = db.query(models.User).filter(models.User.id == booking.customer_id).first() if booking.customer_id else None
        if not payload.get("customer_email") and customer is not None:
            payload["customer_email"] = customer.email
        if not payload.get("customer_name") and customer is not None:
            payload["customer_name"] = customer.full_name or customer.email
    else:
        payload.pop("booking_id", None)
    payment = PaymentCRUD.create(db, payload)
    if booking is not None and payment.status == "completed":
        paid = sum(
            (p.amount or 0) - (p.refunded_amount or 0)
            for p in db.query(models.Payment).filter(models.Payment.booking_id == booking.id, models.Payment.status == "completed").all()
        )
        booking.deposit_paid = round(paid, 2)
        booking.balance_due = round(max((booking.total_price or 0) - paid, 0.0), 2)
        status_now = getattr(booking.status, "value", booking.status)
        if status_now == "pending":
            booking.status = models.BookingStatus.CONFIRMED
        db.commit()
        db.refresh(payment)
        # Unlocks post-deposit / health stages (+ email) and moves the CRM opportunity to "Booked".
        from ...participant_tasks import on_booking_event

        on_booking_event(db, booking.id)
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
    return PaymentService.create_stripe_intent(
        db,
        booking_id=data.booking_id,
        amount=data.amount,
        currency=data.currency,
        idempotency_key=data.idempotency_key,
        customer_email=data.customer_email,
    )


@router.post("/stripe/create-checkout-session")
def stripe_create_checkout_session(
    booking_id: str,
    amount: float,
    currency: str = "usd",
    success_url: str = None,
    cancel_url: str = None,
    idempotency_key: str = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return PaymentService.create_stripe_checkout_session(
        db,
        booking_id=booking_id,
        amount=amount,
        currency=currency,
        success_url=success_url,
        cancel_url=cancel_url,
        idempotency_key=idempotency_key,
    )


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
    return RefundService.create_stripe_refund(
        db,
        payment_id=data.payment_id,
        amount=data.amount,
        reason=data.reason,
        idempotency_key=data.idempotency_key,
    )


# ─── Admin Portal Synchronization Submodules ───────────────────

# 1. Balance Submodule
@router.get("/admin/balance", response_model=schemas.BalanceResponse)
def get_admin_balance(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    all_payments = PaymentCRUD.get_all(db, skip=0, limit=10000)
    
    completed_sum = sum(p.amount for p in all_payments if p.status in ("completed", "partially_refunded"))
    refunded_sum = sum(getattr(p, "refunded_amount", 0.0) or 0.0 for p in all_payments)
    pending_sum = sum(p.amount for p in all_payments if p.status == "pending")

    total_balance = max(0.0, completed_sum - refunded_sum)
    available_balance = max(0.0, completed_sum - refunded_sum)
    pending_balance = pending_sum

    return {
        "total_balance": round(total_balance, 2),
        "available_balance": round(available_balance, 2),
        "pending_balance": round(pending_balance, 2),
    }


# 1b. Payment methods administration (client feedback 26/11) — Master user only.
# Switches + bank-transfer details; gateway secrets stay in env vars and are only
# reported as configured true/false.
@router.get("/admin/payment-methods", response_model=schemas.PaymentMethodsSettingsResponse)
def get_payment_methods(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from ... import payment_settings
    return payment_settings.admin_view(payment_settings.get_or_create_row(db))


@router.put("/admin/payment-methods", response_model=schemas.PaymentMethodsSettingsResponse)
def save_payment_methods(
    data: schemas.PaymentMethodsSettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from ... import payment_settings
    row = payment_settings.update(db, data.model_dump(exclude_unset=True))
    return payment_settings.admin_view(row)


# 2. Business Payments Submodule
@router.get("/admin/business-payments", response_model=List[schemas.BusinessPaymentResponse])
def list_business_payments(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    payments = PaymentCRUD.get_all(db, skip=skip, limit=limit)
    res = []
    for p in payments:
        res.append({
            "booking_id": p.booking_id or "",
            "payment_id": p.id,
            "customer_name": getattr(p, "customer_name", None),
            "customer_email": getattr(p, "customer_email", None),
            "amount": float(p.amount or 0.0),
            "currency": p.currency or "EUR",
            "status": p.status or "completed",
            "payment_method": p.method or "stripe",
            "transaction_date": p.created_at or datetime.utcnow(),
            "stripe_payment_intent_id": getattr(p, "stripe_payment_intent_id", None) or p.provider_ref,
            "receipt_url": getattr(p, "receipt_url", None),
            "refund_status": getattr(p, "refund_status", "none") or "none",
            "paid_at": getattr(p, "paid_at", None),
        })
    return res


# 3. Suppliers Submodule
@router.get("/admin/suppliers", response_model=List[schemas.SupplierPaymentResponse])
def list_supplier_payments(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from ...crud import SupplierPaymentCRUD
    return SupplierPaymentCRUD.get_all(db, skip=skip, limit=limit)


@router.post("/admin/suppliers", response_model=schemas.SupplierPaymentResponse, status_code=201)
def create_supplier_payment(
    data: schemas.SupplierPaymentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from ...crud import SupplierPaymentCRUD, SupplierCRUD
    sup = SupplierCRUD.get_by_id(db, data.supplier_id)
    sup_name = sup.name if sup else "Unknown Supplier"
    return SupplierPaymentCRUD.create(db, {
        "supplier_id": data.supplier_id,
        "booking_id": data.booking_id,
        "supplier_name": sup_name,
        "amount_payable": data.amount_payable,
        "currency": data.currency,
        "payment_status": "pending",
        "settlement_status": "unsettled",
    })


# 4. Payout Accounts Submodule
@router.get("/admin/payout-accounts", response_model=List[schemas.PayoutAccountResponse])
def list_payout_accounts(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from ...crud import PayoutAccountCRUD
    return PayoutAccountCRUD.get_all(db, skip=skip, limit=limit)


@router.post("/admin/payout-accounts", response_model=schemas.PayoutAccountResponse, status_code=201)
def create_payout_account(
    data: schemas.PayoutAccountCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from ...crud import PayoutAccountCRUD
    return PayoutAccountCRUD.create(db, {
        "user_id": data.user_id or current_user.id,
        "account_name": data.account_name or f"{current_user.full_name} Account",
        "account_type": data.account_type,
        "country": data.country,
        "currency": data.currency,
        "is_active": True,
        "details_submitted": True,
        "payouts_enabled": True,
    })


@router.get("/admin/payouts", response_model=List[schemas.PayoutResponse])
def list_payout_history(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from ...crud import PayoutCRUD
    return PayoutCRUD.get_all(db, skip=skip, limit=limit)


@router.post("/admin/payouts", response_model=schemas.PayoutResponse, status_code=201)
def create_payout(
    data: schemas.PayoutCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from ...crud import PayoutCRUD
    import uuid
    return PayoutCRUD.create(db, {
        "payout_account_id": data.payout_account_id,
        "amount": data.amount,
        "currency": data.currency,
        "stripe_payout_id": f"po_{uuid.uuid4().hex[:14]}",
        "transfer_status": "in_transit",
    })


# 5. WeTravel Virtual Cards Submodule
@router.get("/admin/wetravel-cards", response_model=List[schemas.VirtualCardResponse])
def list_virtual_cards(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from ...crud import VirtualCardCRUD
    return VirtualCardCRUD.get_all(db, skip=skip, limit=limit)


@router.post("/admin/wetravel-cards", response_model=schemas.VirtualCardResponse, status_code=201)
def create_virtual_card(
    data: schemas.VirtualCardCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from ...crud import VirtualCardCRUD
    import random
    return VirtualCardCRUD.create(db, {
        "user_id": current_user.id,
        "card_holder_name": data.card_holder_name,
        "last4": str(random.randint(1000, 9999)),
        "brand": "Visa",
        "exp_month": random.randint(1, 12),
        "exp_year": 2028,
        "status": "active",
        "spend_limit": data.spend_limit,
        "spent_amount": 0.0,
        "currency": data.currency,
    })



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
    raw_body = await request.body()
    payload = await request.json()
    return PayPalWebhookService.handle(db, payload, headers=dict(request.headers), raw_body=raw_body)


@router.post("/paypal/refund", response_model=schemas.RefundResponse)
def paypal_refund(
    data: schemas.PayPalRefundRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return RefundService.create_paypal_refund(
        db,
        payment_id=data.payment_id,
        amount=data.amount,
        reason=data.reason,
    )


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
# Global discounts: trip_id omitted/None. Trip-specific: trip_id set -- only
# usable when checking out that exact trip (see DiscountCRUD.get_applicable).
@router.post("/discounts", response_model=schemas.DiscountResponse, status_code=201)
def create_discount(
    data: schemas.DiscountCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    if DiscountCRUD.get_by_code(db, data.code):
        raise HTTPException(status_code=400, detail="A discount with this code already exists")
    return DiscountCRUD.create(db, data.model_dump())


@router.get("/discounts", response_model=List[schemas.DiscountResponse])
def list_discounts(
    trip_id: Optional[str] = None,
    global_only: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    if trip_id:
        return DiscountCRUD.list_for_trip(db, trip_id)
    if global_only:
        return DiscountCRUD.list_global(db)
    return db.query(models.Discount).order_by(models.Discount.created_at.desc()).all()


@router.put("/discounts/{discount_id}", response_model=schemas.DiscountResponse)
def update_discount(
    discount_id: str,
    data: schemas.DiscountUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    discount = DiscountCRUD.get_by_id(db, discount_id)
    if not discount:
        raise HTTPException(status_code=404, detail="Discount not found")
    return DiscountCRUD.update(db, discount, data.model_dump(exclude_unset=True))


@router.delete("/discounts/{discount_id}", status_code=204)
def delete_discount(
    discount_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    discount = DiscountCRUD.get_by_id(db, discount_id)
    if not discount:
        raise HTTPException(status_code=404, detail="Discount not found")
    DiscountCRUD.delete(db, discount)


@router.post("/discounts/validate", response_model=schemas.DiscountResponse)
def validate_discount(
    data: schemas.DiscountValidate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    discount = DiscountCRUD.get_applicable(db, data.code, data.trip_id)
    if not discount:
        raise HTTPException(status_code=404, detail="Discount code not found")
    error = DiscountCRUD.check_validity(discount)
    if error:
        raise HTTPException(status_code=400, detail=error)
    return discount

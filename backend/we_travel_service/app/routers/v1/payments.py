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
from ...middleware.auth import get_current_user, is_staff_user, require_admin, require_staff
from ...models import User

router = APIRouter()

# cf261126 integration: Payments (except Payment methods) is a Staff User
# area (client feedback 26/11), so the ledger, record payment, refunds,
# balance, business payments and discounts take require_staff. The payment
# methods settings stay Master-only (require_admin).


# ─── Payments list (admin) ───────────────────────────────
@router.get("", response_model=List[schemas.PaymentAdminResponse])
def list_payments(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    return PaymentAdminView.list_view(db, skip=skip, limit=limit)


@router.get("/{payment_id}/details", response_model=schemas.PaymentDetailResponse)
def get_payment_details(
    payment_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    return PaymentAdminView.detail_view(db, payment_id)


@router.post("/manual", response_model=schemas.PaymentResponse, status_code=201)
def create_manual_payment(
    data: schemas.PaymentManualCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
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

    # cf261126 payments: a bank-transfer checkout already left a "pending" row for
    # this booking. Recording the money received completes that row instead of
    # adding a second one, so the ledger has one transaction per transfer.
    payment = None
    if booking is not None and (payload.get("status") or "") in ("completed", "partial"):
        pending = _pending_bank_transfer_row(db, booking.id, data.amount, data.currency)
        if pending is not None:
            payment = _complete_pending_row(db, pending, payload)
    if payment is None:
        payment = PaymentCRUD.create(db, payload)
    if booking is not None and payment.status in ("completed", "partial"):
        from ...crud import recalc_booking_paid_totals

        recalc_booking_paid_totals(db, booking)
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
            from ...email_templates import manual_payment_receipt_email
            from ... import email_registry as reg

            # Built-in design until the admin customises "manual_payment_receipt"
            # in Admin → Email templates (audit 30/11 B2).
            subject, body = manual_payment_receipt_email(
                payment_id=payment.id, amount=payment.amount, currency=payment.currency,
                method=payment.method, status=payment.status, provider_ref=payment.provider_ref,
            )
            lang = (getattr(booking, "source_language", None) if booking is not None else None) or "en"
            amount_paid = f"{payment.currency} {payment.amount:.2f}"
            variables = {
                "first_name": (payment.customer_name or "").split(" ")[0],
                "payment_id": payment.id,
                "amount_paid": amount_paid,
                "payment_method": str(payment.method or "").upper(),
                "payment_status": str(payment.status or "").upper(),
                "reference": payment.provider_ref or "",
            }
            variables["payment_details"] = reg.manual_payment_details(
                payment.id, amount_paid, variables["payment_method"], variables["payment_status"],
                payment.provider_ref, lang,
            )
            out = EmailService._custom(db, "manual_payment_receipt", lang, variables, subject, body)
            if out:
                EmailService._send(to=payment.customer_email, subject=out[0], body=out[1])
        except Exception as e:
            print(f"Failed to send payment receipt: {e}")
    return payment


# cf261126 payments
def _pending_bank_transfer_row(db: Session, booking_id: str, amount: float, currency: Optional[str]):
    """The booking's pending bank-transfer payment that an admin-recorded payment
    settles: the one with the same amount (and currency), else the only pending
    bank-transfer row the booking has (e.g. bank charges made the amount differ).
    None when there is no such row or the match is ambiguous."""
    from ...payment_method_guard import classify, BANK_TRANSFER

    rows = [
        p for p in db.query(models.Payment)
        .filter(models.Payment.booking_id == booking_id, models.Payment.status == "pending")
        .order_by(models.Payment.created_at.asc())
        .all()
        if classify(p.method) == BANK_TRANSFER
    ]
    if not rows:
        return None
    cur = (currency or "").strip().upper()
    same_amount = [
        p for p in rows
        if abs((p.amount or 0.0) - (amount or 0.0)) < 0.005
        and (not cur or not p.currency or p.currency.strip().upper() == cur)
    ]
    if same_amount:
        return same_amount[0]
    return rows[0] if len(rows) == 1 else None


def _complete_pending_row(db: Session, payment: models.Payment, payload: dict) -> models.Payment:
    """Turn a pending bank-transfer row into the recorded (paid) payment."""
    import json
    from datetime import timezone

    requested = payment.amount
    if requested is not None and abs(requested - (payload.get("amount") or 0.0)) >= 0.005 and not payment.raw_metadata:
        # Keep what the checkout asked for when the amount received differs.
        payment.raw_metadata = json.dumps({"requested_amount": requested})
    payment.amount = payload.get("amount")
    if payload.get("currency"):
        payment.currency = payload["currency"]
    if payload.get("method"):
        payment.method = payload["method"]
    if payload.get("provider_ref"):
        payment.provider_ref = payload["provider_ref"]
    if payload.get("customer_email") and not payment.customer_email:
        payment.customer_email = payload["customer_email"]
    if payload.get("customer_name") and not payment.customer_name:
        payment.customer_name = payload["customer_name"]
    payment.status = payload.get("status") or "completed"
    if payment.paid_at is None:
        payment.paid_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(payment)
    return payment


def _check_staff_payment_request(db: Session, booking_id: Optional[str], amount: Optional[float]) -> None:
    """A staff payment request must name an existing booking and a positive
    amount (it may exceed the booking total: supplements are charged this way)."""
    if not booking_id:
        raise HTTPException(status_code=400, detail="Choose the booking this payment is for")
    if db.query(models.Booking).filter(models.Booking.id == booking_id).first() is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    if amount is None or amount <= 0:
        raise HTTPException(status_code=400, detail="Enter an amount greater than 0")


# ─── Stripe ─────────────────────────────────────────────
# Release readiness 07/12 (P0): these payment requests take the booking and the
# amount from the request, so they are an Admin Portal tool (Payments → request
# a payment) and need a staff login. Customers pay through the public booking
# flow and payment links, which compute the amount on the server.
@router.post("/stripe/create-intent")
def stripe_create_intent(
    data: schemas.StripeIntentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    from ...payment_method_guard import ensure_enabled
    ensure_enabled(db, "stripe")
    _check_staff_payment_request(db, data.booking_id, data.amount)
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
    current_user: User = Depends(require_staff),
):
    from ...payment_method_guard import ensure_enabled
    ensure_enabled(db, "stripe")
    _check_staff_payment_request(db, booking_id, amount)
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
    current_user: User = Depends(require_staff),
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
    current_user: User = Depends(require_staff),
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
    changes = data.model_dump(exclude_unset=True)
    # cf261126 payments: never store a malformed IBAN / BIC — customers copy them
    # from the public sites. "" still clears a field.
    if changes.get("bank_iban"):
        changes["bank_iban"] = _normalize_iban(changes["bank_iban"])
    if changes.get("bank_swift"):
        changes["bank_swift"] = _normalize_bic(changes["bank_swift"])
    row = payment_settings.update(db, changes)
    return payment_settings.admin_view(row)


# cf261126 payments
def _normalize_iban(value: str) -> str:
    """Validate an IBAN (format + ISO 13616 mod-97 check digits) and return it
    in the printed form, groups of four ("ES91 2100 0418 ..."). 400 if invalid."""
    import re

    compact = re.sub(r"[\s-]", "", str(value)).upper()
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", compact):
        raise HTTPException(status_code=400, detail="The IBAN is not valid. Check the country code, length and characters.")
    rearranged = compact[4:] + compact[:4]
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    if int(digits) % 97 != 1:
        raise HTTPException(status_code=400, detail="The IBAN is not valid: its check digits don't match. Please check it for typos.")
    return " ".join(compact[i:i + 4] for i in range(0, len(compact), 4))


def _normalize_bic(value: str) -> str:
    """Validate a SWIFT/BIC code (8 or 11 characters). 400 if invalid."""
    import re

    compact = re.sub(r"\s", "", str(value)).upper()
    if not re.fullmatch(r"[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?", compact):
        raise HTTPException(status_code=400, detail="The SWIFT/BIC code is not valid. It has 8 or 11 letters and digits, e.g. CAIXESBBXXX.")
    return compact


# 2. Business Payments Submodule
@router.get("/admin/business-payments", response_model=List[schemas.BusinessPaymentResponse])
def list_business_payments(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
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


# cf261126 payments — client feedback 26/11 "Payout Accounts: remove it".
# The supplier-payments, payout-accounts, payouts and "WeTravel cards" routes were
# removed: none of them moved real money (payouts got invented "po_" ids, cards got
# random digits). Their tables/models (supplier_payments, payout_accounts, payouts,
# virtual_cards) are kept so no stored data is lost.


# ─── PayPal ─────────────────────────────────────────────
@router.post("/paypal/create-order")
def paypal_create_order(
    data: schemas.PayPalOrderRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    from ...payment_method_guard import ensure_enabled
    ensure_enabled(db, "paypal")
    _check_staff_payment_request(db, data.booking_id, data.amount)
    return PaymentService.create_paypal_order(db, data.booking_id, data.amount, data.currency)


@router.post("/paypal/capture")
def paypal_capture(
    data: schemas.PayPalCaptureRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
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
    current_user: User = Depends(require_staff),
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
    # A customer may only download the invoice of their own booking (07/12).
    if not is_staff_user(current_user):
        booking = db.query(models.Booking).filter(models.Booking.id == booking_id).first()
        if booking is None or booking.customer_id != current_user.id:
            raise HTTPException(status_code=404, detail="Booking not found")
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
    current_user: User = Depends(require_staff),
):
    if DiscountCRUD.get_by_code(db, data.code):
        raise HTTPException(status_code=400, detail="A discount with this code already exists")
    return DiscountCRUD.create(db, data.model_dump())


@router.get("/discounts", response_model=List[schemas.DiscountResponse])
def list_discounts(
    trip_id: Optional[str] = None,
    global_only: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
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
    current_user: User = Depends(require_staff),
):
    discount = DiscountCRUD.get_by_id(db, discount_id)
    if not discount:
        raise HTTPException(status_code=404, detail="Discount not found")
    return DiscountCRUD.update(db, discount, data.model_dump(exclude_unset=True))


@router.delete("/discounts/{discount_id}", status_code=204)
def delete_discount(
    discount_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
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

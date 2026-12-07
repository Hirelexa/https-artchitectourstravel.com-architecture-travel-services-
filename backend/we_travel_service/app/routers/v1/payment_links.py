import logging
import os
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import models
from ... import schemas
from ...crud import PaymentLinkCRUD, PaymentCRUD
from ...middleware.auth import require_staff  # cf261126 integration: Staff Users manage payment links
from ...models import User
from ...config import settings

logger = logging.getLogger(__name__)

# Admin router mounted at /api/v1/payments/links
admin_router = APIRouter()

# Public router mounted at /api/v1/public/payment-links
public_router = APIRouter()


def _format_link_response(link: models.PaymentLink, request: Optional[Request] = None) -> dict:
    client_base_url = os.getenv("TOURS_FRONTEND_URL")
    if not client_base_url and request:
        origin = request.headers.get("origin") or request.headers.get("referer") or ""
        if "localhost" in origin or "127.0.0.1" in origin:
            client_base_url = "http://localhost:5174"
    if not client_base_url:
        client_base_url = "https://architectural-canvas-three.vercel.app"
    payment_url = f"{client_base_url.rstrip('/')}/pay/{link.token}"
    return {
        "id": link.id,
        "token": link.token,
        "client_name": link.client_name,
        "client_email": link.client_email,
        "client_phone": link.client_phone,
        "tour_reference": link.tour_reference,
        "description": link.description,
        "amount": link.amount,
        "currency": link.currency,
        "status": link.status,
        "expires_at": link.expires_at,
        "paid_at": link.paid_at,
        "payment_method": link.payment_method,
        "provider_ref": link.provider_ref,
        "payment_url": payment_url,
        "booking_id": link.booking_id,
        "payment_id": link.payment_id,
        "created_at": link.created_at,
        "updated_at": link.updated_at,
    }


# ==============================================================================
# Admin Endpoints: /api/v1/payments/links
# ==============================================================================

@admin_router.post("", response_model=schemas.PaymentLinkResponse, status_code=201)
def create_payment_link(
    data: schemas.PaymentLinkCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    if data.amount <= 0:
        raise HTTPException(status_code=400, detail="Amount must be greater than 0")
    if data.booking_id and not db.query(models.Booking.id).filter(models.Booking.id == data.booking_id).first():
        raise HTTPException(status_code=400, detail="Booking not found")

    link = PaymentLinkCRUD.create(db, data.model_dump(), created_by=current_user.id)
    return _format_link_response(link, request)


@admin_router.get("", response_model=List[schemas.PaymentLinkResponse])
def list_payment_links(
    request: Request,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    links = PaymentLinkCRUD.list(db, skip=skip, limit=limit, status=status, search=search)
    return [_format_link_response(l, request) for l in links]


@admin_router.get("/{link_id}", response_model=schemas.PaymentLinkResponse)
def get_payment_link(
    link_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    link = PaymentLinkCRUD.get_by_id(db, link_id)
    if not link:
        raise HTTPException(status_code=404, detail="Payment link not found")
    return _format_link_response(link, request)


@admin_router.post("/{link_id}/cancel", response_model=schemas.PaymentLinkResponse)
def cancel_payment_link(
    link_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    link = PaymentLinkCRUD.get_by_id(db, link_id)
    if not link:
        raise HTTPException(status_code=404, detail="Payment link not found")
    if link.status == "paid":
        raise HTTPException(status_code=400, detail="Cannot cancel an already paid payment link")
    link = PaymentLinkCRUD.cancel(db, link)
    return _format_link_response(link, request)


# ==============================================================================
# Public Client Endpoints: /api/v1/public/payment-links
# ==============================================================================

@public_router.get("/{token}", response_model=schemas.PaymentLinkPublicResponse)
def get_public_payment_link(
    token: str,
    lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    link = PaymentLinkCRUD.get_by_token(db, token)
    if not link:
        raise HTTPException(status_code=404, detail="Payment link not found or invalid")
    
    return {
        "token": link.token,
        "client_name": link.client_name,
        "client_email": link.client_email,
        "tour_reference": link.tour_reference,
        "description": link.description,
        "amount": link.amount,
        "currency": link.currency,
        "status": link.status,
        "expires_at": link.expires_at,
        "paid_at": link.paid_at,
        "provider_ref": link.provider_ref,
    }


@public_router.post("/{token}/create-paypal-order")
def create_link_paypal_order(
    token: str,
    lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    link = PaymentLinkCRUD.get_by_token(db, token)
    if not link:
        raise HTTPException(status_code=404, detail="Payment link not found")
    
    if link.status == "paid":
        raise HTTPException(status_code=400, detail="This payment link has already been paid")
    if link.status == "expired":
        raise HTTPException(status_code=400, detail="This payment link has expired")
    if link.status == "cancelled":
        raise HTTPException(status_code=400, detail="This payment link has been cancelled")

    # The admin on/off switch (Payments -> Payment methods). Only new payments
    # are refused; capturing or confirming one already started still works.
    from ...payment_method_guard import ensure_enabled
    ensure_enabled(db, "paypal")

    from ...integrations.paypal import PayPalClient
    try:
        order = PayPalClient.create_order(
            amount=link.amount,
            currency=link.currency,
            custom_id=f"plink:{link.token}",
        )
        link.paypal_order_id = order.get("order_id")
        db.commit()
        return order
    except Exception as e:
        logger.error("Failed to create PayPal order for link %s: %s", token, str(e))
        raise HTTPException(status_code=400, detail=str(e))


@public_router.post("/{token}/capture-paypal-order")
def capture_link_paypal_order(
    token: str,
    data: dict,
    lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    link = PaymentLinkCRUD.get_by_token(db, token)
    if not link:
        raise HTTPException(status_code=404, detail="Payment link not found")
    
    if link.status == "paid":
        return {"status": "paid", "provider_ref": link.provider_ref, "message": "Already paid"}
    if link.status == "expired":
        raise HTTPException(status_code=400, detail="This payment link has expired")

    # Release readiness 07/12 (P0): only the PayPal order this link created
    # (create-paypal-order, server amount) can pay it — not any order id the
    # browser sends — and only for the link's amount.
    order_id = link.paypal_order_id
    if not order_id:
        raise HTTPException(status_code=400, detail="Start the PayPal payment again")
    sent = (data or {}).get("order_id")
    if sent and sent != order_id:
        raise HTTPException(status_code=400, detail="This PayPal order does not belong to this payment link")

    from ...integrations.paypal import PayPalClient
    from ...services import amount_matches
    try:
        capture_result = PayPalClient.capture_order(order_id)
        status = capture_result.get("status")
        if status == "COMPLETED" and not amount_matches(
            capture_result.get("amount"), link.amount, capture_result.get("currency"), link.currency
        ):
            logger.error("PayPal capture for link %s: %s %s, expected %s %s", token,
                         capture_result.get("amount"), capture_result.get("currency"), link.amount, link.currency)
            raise HTTPException(status_code=400, detail="The amount paid does not match this payment link. Please contact us.")
        if status == "COMPLETED":
            PaymentLinkCRUD.mark_paid(
                db,
                link,
                payment_method="paypal",
                provider_ref=order_id,
                raw_metadata=str(capture_result),
            )
            return {"status": "paid", "provider_ref": order_id}
        else:
            raise HTTPException(status_code=400, detail=f"PayPal order status: {status}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to capture PayPal order for link %s: %s", token, str(e))
        raise HTTPException(status_code=400, detail=str(e))


@public_router.post("/{token}/create-stripe-intent")
def create_link_stripe_intent(
    token: str,
    lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    link = PaymentLinkCRUD.get_by_token(db, token)
    if not link:
        raise HTTPException(status_code=404, detail="Payment link not found")
    
    if link.status == "paid":
        raise HTTPException(status_code=400, detail="This payment link has already been paid")
    if link.status == "expired":
        raise HTTPException(status_code=400, detail="This payment link has expired")
    if link.status == "cancelled":
        raise HTTPException(status_code=400, detail="This payment link has been cancelled")

    from ...payment_method_guard import ensure_enabled
    ensure_enabled(db, "stripe")

    from ...integrations.stripe import StripeClient
    amount_cents = int(round(link.amount * 100))
    try:
        intent = StripeClient.create_payment_intent(
            amount_cents=amount_cents,
            currency=link.currency,
            metadata={
                "payment_link_id": link.id,
                "payment_link_token": link.token,
                "client_name": link.client_name,
                "client_email": link.client_email,
                "tour_reference": link.tour_reference or "",
            },
            receipt_email=link.client_email,
        )
        link.stripe_payment_intent_id = intent.get("payment_intent_id")
        db.commit()
        return intent
    except Exception as e:
        logger.error("Failed to create Stripe Intent for link %s: %s", token, str(e))
        raise HTTPException(status_code=400, detail=str(e))


@public_router.post("/{token}/confirm")
def confirm_link_payment(
    token: str,
    data: schemas.PaymentLinkConfirmRequest,
    lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    link = PaymentLinkCRUD.get_by_token(db, token)
    if not link:
        raise HTTPException(status_code=404, detail="Payment link not found")
    
    if link.status == "paid":
        return {"status": "paid", "provider_ref": link.provider_ref, "message": "Already paid"}
    if link.status == "expired":
        raise HTTPException(status_code=400, detail="This payment link has expired")
    if link.status == "cancelled":
        raise HTTPException(status_code=400, detail="This payment link has been cancelled")

    # Release readiness 07/12 (P0): the browser's word is never enough. This
    # endpoint only finalises a card payment for the Stripe PaymentIntent this
    # link created (create-stripe-intent), after Stripe confirms it succeeded
    # for the link's amount. PayPal payments go through capture-paypal-order;
    # bank transfers are recorded by staff in the Admin.
    method = (data.payment_method or "").lower()
    ref = (data.provider_ref or "").strip()
    if method not in ("stripe", "card"):
        raise HTTPException(status_code=400, detail="This payment method cannot be confirmed here")
    if not ref or not link.stripe_payment_intent_id or ref != link.stripe_payment_intent_id:
        raise HTTPException(status_code=400, detail="This card payment does not belong to this payment link")

    from ...integrations.stripe import StripeClient
    from ...services import amount_matches
    try:
        intent = StripeClient.retrieve_payment_intent(ref)
    except Exception as e:
        logger.error("Could not verify Stripe intent %s for link %s: %s", ref, token, str(e))
        raise HTTPException(status_code=502, detail="We could not verify the card payment yet. Please try again in a moment.")

    status = intent.get("status")
    if status == "processing":
        # Stripe still settling: the webhook (or a later confirm) finishes it.
        return {"status": "processing", "provider_ref": ref}
    if status != "succeeded":
        raise HTTPException(status_code=400, detail=f"The card payment is not complete (status: {status}).")
    received = intent.get("amount_received")
    if received is None:
        received = intent.get("amount")
    received = (received / 100.0) if isinstance(received, (int, float)) else None
    if not amount_matches(received, link.amount, intent.get("currency"), link.currency):
        logger.error("Stripe intent %s for link %s: %s %s, expected %s %s", ref, token,
                     received, intent.get("currency"), link.amount, link.currency)
        raise HTTPException(status_code=400, detail="The amount paid does not match this payment link. Please contact us.")

    PaymentLinkCRUD.mark_paid(
        db,
        link,
        payment_method="stripe",
        provider_ref=ref,
        raw_metadata=data.raw_metadata,
    )
    return {"status": "paid", "provider_ref": ref}

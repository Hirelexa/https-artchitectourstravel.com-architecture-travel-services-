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

    order_id = data.get("order_id") or link.paypal_order_id
    if not order_id:
        raise HTTPException(status_code=400, detail="Missing order_id")

    from ...integrations.paypal import PayPalClient
    try:
        capture_result = PayPalClient.capture_order(order_id)
        status = capture_result.get("status")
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

    method = data.payment_method.lower()
    ref = data.provider_ref

    # Server-side verification for Stripe
    if method in ("stripe", "card") and ref.startswith("pi_"):
        try:
            from ...integrations.stripe import StripeClient
            intent = StripeClient.retrieve_payment_intent(ref)
            if intent.get("status") not in ("succeeded", "processing"):
                raise HTTPException(status_code=400, detail=f"Stripe payment status is {intent.get('status')}")
        except Exception as e:
            logger.warning("Could not verify Stripe intent %s: %s", ref, str(e))

    PaymentLinkCRUD.mark_paid(
        db,
        link,
        payment_method=method,
        provider_ref=ref,
        raw_metadata=data.raw_metadata,
    )
    return {"status": "paid", "provider_ref": ref}

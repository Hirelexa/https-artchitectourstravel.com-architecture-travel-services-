import uuid
import json as _json
import os
import urllib.request
import urllib.parse
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from typing import List, Optional

from ...db_config import get_db
from ... import schemas
from ...crud import (
    BookingCRUD, InvoiceCRUD, UserCRUD, DiscountCRUD,
    TeamMemberCRUD, TripReviewCRUD, ReferenceCRUD,
    PaymentMethodCRUD, PartnerHubCRUD, TrustVerificationCRUD,
    NotificationSettingsCRUD, WidgetConfigCRUD, CRMEmailSettingsCRUD,
)
from ...services import BookingService, PaymentService
from ...middleware.auth import get_current_user, require_roles
from ...models import User
from ...utils.security import verify_password, hash_password

router = APIRouter()


# ════════════════════════════════════════
#  PROFILE
# ════════════════════════════════════════
@router.get("/profile", response_model=schemas.UserResponse)
def get_profile(current_user: User = Depends(get_current_user)):
    return current_user


@router.put("/profile", response_model=schemas.UserResponse)
def update_profile(
    data: schemas.UserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return UserCRUD.update(db, current_user, data.model_dump(exclude_none=True))


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    data: schemas.ChangePasswordRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not verify_password(data.current_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    UserCRUD.update(db, current_user, {"hashed_password": hash_password(data.new_password)})


# ════════════════════════════════════════
#  BOOKINGS
# ════════════════════════════════════════
@router.get("/bookings", response_model=List[schemas.BookingResponse])
def my_bookings(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return BookingCRUD.get_by_customer(db, current_user.id)


@router.get("/bookings/{booking_id}", response_model=schemas.BookingResponse)
def get_my_booking(
    booking_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = BookingCRUD.get_by_id(db, booking_id)
    if not booking or booking.customer_id != current_user.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    return booking


@router.post("/bookings/{booking_id}/participants", response_model=schemas.BookingParticipantResponse, status_code=201)
def add_participant(
    booking_id: str,
    data: schemas.BookingParticipantCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = BookingCRUD.get_by_id(db, booking_id)
    if not booking or booking.customer_id != current_user.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    return BookingCRUD.add_participant(db, booking_id, data.model_dump())


@router.get("/invoices/{booking_id}", response_model=schemas.InvoiceResponse)
def get_invoice(
    booking_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = BookingCRUD.get_by_id(db, booking_id)
    if not booking or booking.customer_id != current_user.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    invoice = InvoiceCRUD.get_by_booking(db, booking_id)
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice


@router.post("/payments")
def pay_balance(
    data: schemas.StripeIntentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = BookingCRUD.get_by_id(db, data.booking_id)
    if not booking or booking.customer_id != current_user.id:
        raise HTTPException(status_code=404, detail="Booking not found")
    from ...payment_method_guard import ensure_enabled
    ensure_enabled(db, "stripe")
    return PaymentService.create_stripe_intent(db, data.booking_id, data.amount, data.currency)


# ════════════════════════════════════════
#  TEAM MEMBERS
# ════════════════════════════════════════
@router.get("/team-members", response_model=List[schemas.TeamMemberResponse])
def list_team_members(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    return TeamMemberCRUD.get_all(db, current_user.id)


@router.post("/team-members", response_model=schemas.TeamMemberResponse, status_code=201)
def create_team_member(
    data: schemas.TeamMemberCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    return TeamMemberCRUD.create(db, current_user.id, data.model_dump())


@router.get("/team-members/{member_id}", response_model=schemas.TeamMemberResponse)
def get_team_member(
    member_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    member = TeamMemberCRUD.get_by_id(db, member_id)
    if not member or member.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Team member not found")
    return member


@router.put("/team-members/{member_id}", response_model=schemas.TeamMemberResponse)
def update_team_member(
    member_id: str,
    data: schemas.TeamMemberUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    member = TeamMemberCRUD.get_by_id(db, member_id)
    if not member or member.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Team member not found")
    return TeamMemberCRUD.update(db, member, data.model_dump(exclude_none=True))


@router.delete("/team-members/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_team_member(
    member_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    member = TeamMemberCRUD.get_by_id(db, member_id)
    if not member or member.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Team member not found")
    TeamMemberCRUD.delete(db, member)


# ════════════════════════════════════════
#  REVIEWS OF YOUR TRIPS
# ════════════════════════════════════════
@router.get("/reviews", response_model=List[schemas.TripReviewResponse])
def list_reviews(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return TripReviewCRUD.get_all(db)


@router.post("/reviews", response_model=schemas.TripReviewResponse, status_code=201)
def create_review(
    data: schemas.TripReviewCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return TripReviewCRUD.create(db, current_user.id, data.model_dump())


@router.get("/reviews/{review_id}", response_model=schemas.TripReviewResponse)
def get_review(
    review_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    review = TripReviewCRUD.get_by_id(db, review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    return review


@router.put("/reviews/{review_id}", response_model=schemas.TripReviewResponse)
def update_review(
    review_id: str,
    data: schemas.TripReviewUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    review = TripReviewCRUD.get_by_id(db, review_id)
    if not review or review.reviewer_id != current_user.id:
        raise HTTPException(status_code=404, detail="Review not found")
    return TripReviewCRUD.update(db, review, data.model_dump(exclude_none=True))


@router.delete("/reviews/{review_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_review(
    review_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    review = TripReviewCRUD.get_by_id(db, review_id)
    if not review or review.reviewer_id != current_user.id:
        raise HTTPException(status_code=404, detail="Review not found")
    TripReviewCRUD.delete(db, review)


@router.post("/reviews/{review_id}/reply", response_model=schemas.TripReviewResponse)
def reply_to_review(
    review_id: str,
    data: schemas.TripReviewReply,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    review = TripReviewCRUD.get_by_id(db, review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    return TripReviewCRUD.update(db, review, {"reply": data.reply, "replied_at": datetime.utcnow()})


@router.put("/reviews/{review_id}/feature", response_model=schemas.TripReviewResponse)
def toggle_feature_review(
    review_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    review = TripReviewCRUD.get_by_id(db, review_id)
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    return TripReviewCRUD.update(db, review, {"is_featured": not review.is_featured})


# ════════════════════════════════════════
#  YOUR REFERENCES
# ════════════════════════════════════════
@router.get("/references/received", response_model=List[schemas.ReferenceResponse])
def list_received_references(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return ReferenceCRUD.get_received(db, current_user.id)


@router.get("/references/written", response_model=List[schemas.ReferenceResponse])
def list_written_references(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return ReferenceCRUD.get_written(db, current_user.id)


@router.post("/references", response_model=schemas.ReferenceResponse, status_code=201)
def create_reference(
    data: schemas.ReferenceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if data.to_user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot write a reference for yourself")
    return ReferenceCRUD.create(db, current_user.id, data.model_dump())


@router.get("/references/{ref_id}", response_model=schemas.ReferenceResponse)
def get_reference(
    ref_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ref = ReferenceCRUD.get_by_id(db, ref_id)
    if not ref:
        raise HTTPException(status_code=404, detail="Reference not found")
    if ref.from_user_id != current_user.id and ref.to_user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    return ref


@router.put("/references/{ref_id}", response_model=schemas.ReferenceResponse)
def update_reference(
    ref_id: str,
    data: schemas.ReferenceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ref = ReferenceCRUD.get_by_id(db, ref_id)
    if not ref or ref.from_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Reference not found")
    return ReferenceCRUD.update(db, ref, data.model_dump(exclude_none=True))


@router.delete("/references/{ref_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reference(
    ref_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ref = ReferenceCRUD.get_by_id(db, ref_id)
    if not ref or ref.from_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Reference not found")
    ReferenceCRUD.delete(db, ref)


# ════════════════════════════════════════
#  PAYMENT SETTINGS (METHODS)
# ════════════════════════════════════════
@router.get("/payment-methods", response_model=List[schemas.PaymentMethodResponse])
def list_payment_methods(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    return PaymentMethodCRUD.get_all(db, current_user.id)


@router.post("/payment-methods", response_model=schemas.PaymentMethodResponse, status_code=201)
def add_payment_method(
    data: schemas.PaymentMethodCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    return PaymentMethodCRUD.create(db, current_user.id, data.model_dump())


@router.put("/payment-methods/{method_id}/default", response_model=schemas.PaymentMethodResponse)
def set_default_payment_method(
    method_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    method = PaymentMethodCRUD.get_by_id(db, method_id)
    if not method or method.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Payment method not found")
    return PaymentMethodCRUD.set_default(db, current_user.id, method_id)


@router.delete("/payment-methods/{method_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_payment_method(
    method_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    method = PaymentMethodCRUD.get_by_id(db, method_id)
    if not method or method.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Payment method not found")
    PaymentMethodCRUD.delete(db, method)


# ════════════════════════════════════════
#  GLOBAL DISCOUNTS
# ════════════════════════════════════════
@router.get("/discounts", response_model=List[schemas.DiscountResponse])
def list_discounts(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    from ...models import Discount
    return db.query(Discount).all()


@router.post("/discounts", response_model=schemas.DiscountResponse, status_code=201)
def create_discount(
    data: schemas.PortalDiscountCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    existing = DiscountCRUD.get_by_code(db, data.code)
    if existing:
        raise HTTPException(status_code=400, detail="Discount code already exists")
    return DiscountCRUD.create(db, data.model_dump())


@router.get("/discounts/{discount_id}", response_model=schemas.DiscountResponse)
def get_discount(
    discount_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    discount = DiscountCRUD.get_by_id(db, discount_id)
    if not discount:
        raise HTTPException(status_code=404, detail="Discount not found")
    return discount


@router.delete("/discounts/{discount_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_discount(
    discount_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    discount = DiscountCRUD.get_by_id(db, discount_id)
    if not discount:
        raise HTTPException(status_code=404, detail="Discount not found")
    db.delete(discount)
    db.commit()


# ════════════════════════════════════════
#  WETRAVEL PARTNER HUB
# ════════════════════════════════════════
@router.get("/partner-hub", response_model=schemas.PartnerHubResponse)
def get_partner_hub(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager", "supplier")),
):
    hub = PartnerHubCRUD.get_by_user(db, current_user.id)
    if not hub:
        hub = PartnerHubCRUD.upsert(db, current_user.id, {})
    return hub


@router.put("/partner-hub", response_model=schemas.PartnerHubResponse)
def update_partner_hub(
    data: schemas.PartnerHubUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager", "supplier")),
):
    return PartnerHubCRUD.upsert(db, current_user.id, data.model_dump(exclude_none=True))


# ════════════════════════════════════════
#  TRUST & VERIFICATION
# ════════════════════════════════════════
@router.get("/trust-verification", response_model=schemas.TrustVerificationResponse)
def get_trust_verification(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tv = TrustVerificationCRUD.get_by_user(db, current_user.id)
    if not tv:
        tv = TrustVerificationCRUD.upsert(db, current_user.id, {})
    return tv


@router.put("/trust-verification", response_model=schemas.TrustVerificationResponse)
def update_trust_verification(
    data: schemas.TrustVerificationUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return TrustVerificationCRUD.upsert(db, current_user.id, data.model_dump(exclude_none=True))


# ════════════════════════════════════════
#  NOTIFICATION SETTINGS
# ════════════════════════════════════════
@router.get("/notifications", response_model=schemas.NotificationSettingsResponse)
def get_notification_settings(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ns = NotificationSettingsCRUD.get_by_user(db, current_user.id)
    if not ns:
        ns = NotificationSettingsCRUD.upsert(db, current_user.id, {})
    return ns


@router.put("/notifications", response_model=schemas.NotificationSettingsResponse)
def update_notification_settings(
    data: schemas.NotificationSettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return NotificationSettingsCRUD.upsert(db, current_user.id, data.model_dump(exclude_none=True))


# ════════════════════════════════════════
#  WEBSITE WIDGETS
# ════════════════════════════════════════
@router.get("/widget-config", response_model=schemas.WidgetConfigResponse)
def get_widget_config(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    wc = WidgetConfigCRUD.get_by_user(db, current_user.id)
    if not wc:
        wc = WidgetConfigCRUD.upsert(db, current_user.id, {})
    return wc


@router.put("/widget-config", response_model=schemas.WidgetConfigResponse)
def update_widget_config(
    data: schemas.WidgetConfigUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    return WidgetConfigCRUD.upsert(db, current_user.id, data.model_dump(exclude_none=True))


@router.post("/widget-config/api-key", response_model=schemas.WidgetConfigResponse)
def regenerate_api_key(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    new_key = str(uuid.uuid4()).replace("-", "")
    return WidgetConfigCRUD.set_api_key(db, current_user.id, new_key)


# ════════════════════════════════════════
#  CRM EMAIL SETTINGS (platform tests 25/11 §3.3 — see app/integrations/crm_mail.py)
# ════════════════════════════════════════
def _ces_out(row) -> schemas.CRMEmailSettingsResponse:
    from ...integrations import crm_mail

    out = schemas.CRMEmailSettingsResponse.model_validate(row)
    out.gmail_configured = crm_mail.provider_configured("gmail")
    out.outlook_configured = crm_mail.provider_configured("outlook")
    return out


@router.get("/crm-email", response_model=schemas.CRMEmailSettingsResponse)
def get_crm_email_settings(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager", "staff")),
):
    ces = CRMEmailSettingsCRUD.get_by_user(db, current_user.id)
    if not ces:
        ces = CRMEmailSettingsCRUD.upsert(db, current_user.id, {})
    return _ces_out(ces)


@router.put("/crm-email", response_model=schemas.CRMEmailSettingsResponse)
def update_crm_email_settings(
    data: schemas.CRMEmailSettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager", "staff")),
):
    # Only the sync preference: tokens / mailbox / connection state are set by
    # the OAuth callback alone and never accepted from the browser.
    changes = {}
    if data.sync_enabled is not None:
        changes["sync_enabled"] = bool(data.sync_enabled)
    return _ces_out(CRMEmailSettingsCRUD.upsert(db, current_user.id, changes))


@router.delete("/crm-email/disconnect", response_model=schemas.CRMEmailSettingsResponse)
def disconnect_crm_email(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager", "staff")),
):
    from ...integrations import crm_mail

    ces = crm_mail.disconnect(db, current_user.id)
    if not ces:
        raise HTTPException(status_code=404, detail="CRM email settings not found")
    return _ces_out(ces)


@router.post("/crm-email/sync")
def sync_crm_email_now(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager", "staff")),
):
    """"Sync now": recent messages of the connected mailbox that involve a CRM contact."""
    from ...integrations import crm_mail

    row = CRMEmailSettingsCRUD.get_by_user(db, current_user.id)
    try:
        if row is None or not row.is_connected:
            raise crm_mail.MailNotConnected("Connect your Gmail or Outlook mailbox first")
        result = crm_mail.sync_mailbox(db, row)
    except crm_mail.MailError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))
    db.refresh(row)
    return {**result, "settings": _ces_out(row)}


# ════════════════════════════════════════
#  CRM EMAIL — OAUTH
# ════════════════════════════════════════
@router.get("/crm-email/oauth/{provider}")
def initiate_crm_oauth(
    provider: str,
    current_user: User = Depends(require_roles("admin", "manager", "staff")),
):
    from ...integrations import crm_mail

    try:
        return {"auth_url": crm_mail.auth_url(provider, current_user.id), "redirect_uri": crm_mail.redirect_uri(provider)}
    except crm_mail.MailError as exc:
        raise HTTPException(status_code=400 if provider not in crm_mail.PROVIDERS else exc.status, detail=str(exc))


@router.get("/crm-email/oauth/{provider}/callback")
def crm_oauth_callback(
    provider: str,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    error_description: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """Provider redirect target. Always sends the browser back to the admin
    (Account → CRM Email Settings) with ?crm=connected or ?crm=error&reason=…"""
    from ...integrations import crm_mail

    if provider not in crm_mail.PROVIDERS:
        return RedirectResponse(crm_mail.admin_url(crm="error", reason="Unknown email provider"))
    if error or not code:
        reason = error_description or error or "The sign-in was cancelled"
        if error == "access_denied":
            reason = "Access was not granted — the mailbox was not connected"
        return RedirectResponse(crm_mail.admin_url(crm="error", provider=provider, reason=reason[:200]))
    try:
        crm_mail.complete_connect(db, provider, code, state or "")
    except crm_mail.MailError as exc:
        db.rollback()
        return RedirectResponse(crm_mail.admin_url(crm="error", provider=provider, reason=str(exc)[:200]))
    except Exception:  # noqa: BLE001
        db.rollback()
        return RedirectResponse(crm_mail.admin_url(crm="error", provider=provider, reason="Unexpected error while connecting"))
    return RedirectResponse(crm_mail.admin_url(crm="connected", provider=provider))


# ════════════════════════════════════════
#  USER SEARCH (for reference recipient)
# ════════════════════════════════════════
@router.get("/users/search")
def search_user_by_email(
    email: str = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    user = db.query(User).filter(User.email == email).first()
    if not user:
        raise HTTPException(status_code=404, detail="No user found with that email address")
    if user.id == current_user.id:
        raise HTTPException(status_code=400, detail="You cannot write a reference for yourself")
    return {"id": user.id, "email": user.email, "full_name": user.full_name or user.email}

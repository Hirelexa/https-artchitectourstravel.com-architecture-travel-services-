"""Router for the standalone "Make Your Own Trip" (MOT) product.

MOT is a separate entity — its own catalogue (`mot_trip_configs`), its own
bookings (`mot_bookings`) and payments (`mot_payment_schedules`). It never
touches the regular `trips` / `bookings` tables.

  /we-travel/api/v1/mot/public/*   — unauthenticated storefront + booking
  /we-travel/api/v1/mot/admin/*    — require_admin
"""
import json
import logging
import os
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from sqlalchemy.orm import Session

from ..db_config import get_db
from ..middleware.auth import require_admin
from .. import models
from ..schemas import mot_schemas as S
from .. import mot_service as svc
from ..integrations.servivuelo_client import search_servivuelo_flights

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/mot", tags=["Make Your Own Trip (MOT)"])


def optional_customer_login(authorization: str | None = Header(None)) -> str | None:
    """Decode an optional customer bearer token (signed with JWT_SECRET, same as
    the regular public booking flow). Returns the user id or None (guest)."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    secret = os.getenv("JWT_SECRET", "super-secret-travel-os-jwt-signing-key-2026")
    algorithm = os.getenv("JWT_ALGORITHM", "HS256")
    try:
        import jwt as pyjwt
        payload = pyjwt.decode(token, secret, algorithms=[algorithm], leeway=300)
        if payload.get("type") == "access" and payload.get("sub"):
            return payload["sub"]
    except Exception:
        pass
    return None


def _cfg_by_slug(db: Session, slug: str, *, published_only: bool = False) -> models.MOTTripConfig:
    q = db.query(models.MOTTripConfig).filter(
        models.MOTTripConfig.slug == slug,
        models.MOTTripConfig.trip_id == None,
    )
    cfg = q.first()
    if not cfg:
        cfg = db.query(models.MOTTripConfig).filter(
            models.MOTTripConfig.id == slug,
            models.MOTTripConfig.trip_id == None,
        ).first()
    if not cfg:
        raise HTTPException(status_code=404, detail="MOT trip not found")
    if published_only and (
        cfg.status != models.MOTTripStatus.PUBLISHED or not cfg.is_mot_enabled
    ):
        raise HTTPException(status_code=404, detail="MOT trip not found")
    return cfg


def _cfg_by_id(db: Session, trip_id: str) -> models.MOTTripConfig:
    cfg = db.query(models.MOTTripConfig).filter(models.MOTTripConfig.id == trip_id).first()
    if not cfg:
        cfg = db.query(models.MOTTripConfig).filter(models.MOTTripConfig.slug == trip_id).first()
    if not cfg:
        raise HTTPException(status_code=404, detail="MOT trip not found")
    return cfg


def _apply_write(db: Session, cfg: models.MOTTripConfig, body: S.MOTTripWriteBase) -> None:
    data = body.model_dump(exclude_unset=True)
    simple = {
        "title", "destination", "country", "summary", "hero_image", "currency",
        "min_days", "starting_price", "booking_lead_days", "min_pax", "max_pax",
        "deposit_per_person", "pre_night_price_per_person", "is_mot_enabled",
        "duration_flex_days", "extra_night_land_price_per_person",
        "flight_service_fee", "flight_card_fee_percent",
        "co2_min_amount", "co2_max_amount", "transportation",
    }
    for key in simple & data.keys():
        setattr(cfg, key, data[key])
    if "packages" in data:
        cfg.packages_json = json.dumps([
            p.model_dump(mode="json") if hasattr(p, "model_dump") else p
            for p in data["packages"]
        ])
    if "status" in data:
        cfg.status = models.MOTTripStatus(data["status"])
    if "activity_level" in data:
        cfg.activity_level = models.ActivityLevel(data["activity_level"])
    if "gallery" in data:
        cfg.gallery_json = json.dumps(data["gallery"])
    if "season_months" in data:
        cfg.season_months_json = json.dumps(data["season_months"])
    if "start_weekdays" in data:
        cfg.start_weekdays_json = json.dumps(data["start_weekdays"])
    if "city_nights" in data:
        cfg.city_nights_json = json.dumps([c for c in data["city_nights"]])
    if "booking_conditions" in data:
        cfg.booking_conditions_json = json.dumps({"lines": data["booking_conditions"]})
    if "cancellation_terms" in data:
        cfg.cancellation_terms_json = json.dumps({"policy_lines": data["cancellation_terms"]})
    if "included" in data:
        cfg.included_json = json.dumps(data["included"])
    if "not_included" in data:
        cfg.not_included_json = json.dumps(data["not_included"])
    if "hotels" in data:
        cfg.hotels_json = json.dumps([
            h.model_dump(mode="json") if hasattr(h, "model_dump") else h
            for h in data["hotels"]
        ])
    if "payment_schedule_template" in data:
        cfg.payment_schedule_template_json = json.dumps(data["payment_schedule_template"])


# ════════════════════════════════════════════════════════════════════════
#  PUBLIC — storefront + booking (unauthenticated)
# ════════════════════════════════════════════════════════════════════════
@router.get("/public/trips", response_model=list[S.MOTTripListItem])
def public_list_trips(lang: Optional[str] = Query(None), db: Session = Depends(get_db)):
    # Published MOT trips
    items = svc.list_public_trips(db)
    if lang:
        from ..utils.mot_translation import get_ready_mot_overlay, translate_mot_trip_list_item
        translated = []
        for item in items:
            overlay = get_ready_mot_overlay(db, item["id"], lang, list_only=True)
            if overlay:
                item = {**item, **overlay}
            else:
                item = translate_mot_trip_list_item(db, item, lang)
            translated.append(item)
        items = translated
    return [S.MOTTripListItem(**item) for item in items]


@router.get("/public/trips/{slug}", response_model=S.MOTTripPublicOut)
def public_get_trip(slug: str, lang: Optional[str] = Query(None), db: Session = Depends(get_db)):
    cfg = svc.get_or_materialise_config(db, slug)
    if not cfg or cfg.status != models.MOTTripStatus.PUBLISHED or not cfg.is_mot_enabled:
        raise HTTPException(status_code=404, detail="MOT trip not found")
    data = svc.serialize_trip(cfg)
    if lang:
        from ..utils.mot_translation import get_ready_mot_overlay, translate_mot_trip_detail
        overlay = get_ready_mot_overlay(db, cfg.id, lang)
        if overlay:
            data = {**data, **overlay}
        else:
            data = translate_mot_trip_detail(db, data, lang)
    # QA 12/12 #3: the insurance clauses PDF from Admin → Site settings →
    # Booking defaults (the wizard links it from the insurance add-on).
    from ..site_settings import insurance_clauses_url
    data["insurance_clauses_url"] = insurance_clauses_url(db)
    return S.MOTTripPublicOut(**data)


@router.get("/public/trips/{slug}/available-dates", response_model=S.MOTAvailableDatesOut)
def public_available_dates(
    slug: str,
    year: int = Query(default=None, ge=2025, le=2035),
    db: Session = Depends(get_db),
):
    cfg = svc.get_or_materialise_config(db, slug)
    if not cfg:
        raise HTTPException(status_code=404, detail="MOT trip not found")
    return svc.available_dates(cfg, year or date.today().year + 1)


_DEFAULT_HOTEL_IMAGE = "https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=800&q=80"


@router.post("/public/hotels/search")
def public_search_hotels(req: S.MOTHotelSearchRequest, db: Session = Depends(get_db)):
    """Returns the admin-curated hotel options for this trip's city (Make Your
    Own Trip -> Hotels in the admin portal) instead of a live Booking.com
    search -- the admin picks the exact hotels offered, not a third-party API."""
    cfg = _cfg_by_slug(db, req.slug, published_only=True)
    nights = max(1, (req.checkout - req.checkin).days)
    hotels = [
        {
            "hotel_id": h["id"],
            "name": h["name"],
            "rating": h["rating"],
            "stars": 0,
            "address": h["location"] or h["city"],
            "image_url": h["image_url"] or _DEFAULT_HOTEL_IMAGE,
            # Only what the admin actually set — no invented "Standard Room".
            "room_type": None,
            "bed_type": h["bed_type"],
            "capacity": svc.BED_CAPACITY.get(h["bed_type"]) if h["bed_type"] else None,
            "price_per_night": h["price_per_night"],
            "total_price": round(h["price_per_night"] * nights * req.rooms, 2),
            "currency": h["currency"],
            "cancellation_policy": "As per hotel policy",
        }
        for h in svc.hotels_for_city(cfg, req.city)
    ]
    return {"city": req.city, "hotels": hotels}


@router.post("/public/flights/search", response_model=S.MOTFlightSearchResponse)
async def public_search_flights(req: S.MOTFlightSearchRequest):
    """Single-flight or multi-destination flight search (Aramix / Servivuelo).
    Returns {flights, alternatives, message, search_id} — see MOTFlightSearchResponse."""
    return await search_servivuelo_flights(**req.to_service_kwargs())


@router.get("/public/flights/airports", response_model=list[S.MOTAirport])
def public_flight_airports(q: str | None = Query(None, description="IATA or name fragment"),
                           limit: int = Query(20, ge=1, le=50)):
    """Airport / city / rail-station lookup for the From & To pickers."""
    from ..integrations.servivuelo_client import list_airports
    return list_airports(q, limit)


@router.post("/public/quote", response_model=S.MOTQuoteResponse)
def public_quote(req: S.MOTQuoteRequest, db: Session = Depends(get_db)):
    cfg = svc.get_or_materialise_config(db, req.slug)
    if not cfg or cfg.status != models.MOTTripStatus.PUBLISHED or not cfg.is_mot_enabled:
        raise HTTPException(status_code=404, detail="MOT trip not found")
    try:
        return svc.create_quote(db, cfg, req)
    except svc.PricingError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/public/checkout", response_model=S.MOTCheckoutResponse)
def public_checkout(
    req: S.MOTCheckoutRequest,
    request: Request,
    db: Session = Depends(get_db),
    user_id: str | None = Depends(optional_customer_login),
):
    # cf261126 payments: the same Admin → Payments → Payment methods switches as
    # the regular checkout — a method that is switched off is refused (400).
    from ..payment_method_guard import ensure_enabled
    ensure_enabled(db, req.payment_method)
    try:
        return svc.checkout(db, req, user_id, api_base_url=str(request.base_url))
    except svc.PricingError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


# ── Global Payments Open Banking (Bank Transfer → pay by bank) ──────────────
@router.post("/public/checkout/{booking_id}/bank-status", response_model=S.MOTConfirmPaymentResponse)
def public_bank_payment_status(booking_id: str, db: Session = Depends(get_db)):
    """Polled by the return page after the customer comes back from their bank.
    Status is looked up server-to-server with Global Payments — the redirect's
    query string is never trusted."""
    try:
        return svc.confirm_bank_payment(db, booking_id)
    except svc.PricingError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/public/checkout/{booking_id}/bank-retry", response_model=S.MOTBankPaymentRetryResponse)
def public_bank_payment_retry(booking_id: str, req: S.MOTBankPaymentRetryRequest,
                              request: Request, db: Session = Depends(get_db)):
    from ..payment_method_guard import ensure_enabled
    ensure_enabled(db, "openbank")
    try:
        return svc.retry_bank_payment(db, booking_id, req.bank_return_url, str(request.base_url))
    except svc.PricingError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/public/bank-payment/webhook")
async def public_bank_payment_webhook(request: Request, db: Session = Depends(get_db)):
    """Global Payments status_url. Signed with X-GP-Signature (sha512 of body + app key)."""
    raw = await request.body()
    try:
        ok = svc.handle_bank_payment_webhook(db, raw, request.headers.get("x-gp-signature"))
    except svc.PricingError as exc:
        # Transient (e.g. GP lookup failed) — non-2xx so GP retries the notification.
        logger.error("GP bank payment webhook processing failed: %s", exc)
        raise HTTPException(status_code=503, detail="retry")
    if not ok:
        raise HTTPException(status_code=401, detail="Invalid signature")
    return {"received": True}


@router.post("/public/checkout/{booking_id}/retry-payment", response_model=S.MOTRetryPaymentResponse)
def public_retry_payment(booking_id: str, db: Session = Depends(get_db)):
    """Issues a new PayPal order for an existing unpaid booking — used when the
    buyer's funding source is declined and PayPal restarts the button, so the
    retry doesn't create a second full booking via /checkout."""
    from ..payment_method_guard import ensure_enabled
    ensure_enabled(db, "paypal")
    try:
        order_id = svc.create_paypal_order_for_booking(db, booking_id)
        return S.MOTRetryPaymentResponse(paypal_order_id=order_id)
    except svc.PricingError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/public/checkout/confirm", response_model=S.MOTConfirmPaymentResponse)
def public_confirm_payment(req: S.MOTConfirmPaymentRequest, db: Session = Depends(get_db)):
    try:
        if req.order_id:
            return svc.confirm_paypal_payment(db, req.order_id, req.booking_id)
        if req.payment_intent_id:
            return svc.confirm_payment(db, req.booking_id, req.payment_intent_id)
        raise HTTPException(status_code=422, detail="payment_intent_id or order_id is required")
    except svc.PricingError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


# ════════════════════════════════════════════════════════════════════════
#  ADMIN — MOT trip catalogue (require_admin)
# ════════════════════════════════════════════════════════════════════════
@router.get("/admin/trips", response_model=list[S.MOTTripListItem],
            dependencies=[Depends(require_admin)])
def admin_list_trips(lang: Optional[str] = Query(None), db: Session = Depends(get_db)):
    rows = db.query(models.MOTTripConfig).order_by(
        models.MOTTripConfig.updated_at.desc().nullslast(),
        models.MOTTripConfig.created_at.desc().nullslast(),
    ).all()
    items = [svc.list_item(c) for c in rows]
    if lang:
        from ..utils.mot_translation import get_ready_mot_overlay, translate_mot_trip_list_item
        translated = []
        for item in items:
            overlay = get_ready_mot_overlay(db, item["id"], lang, list_only=True)
            if overlay:
                item = {**item, **overlay}
            else:
                item = translate_mot_trip_list_item(db, item, lang)
            translated.append(item)
        items = translated
    return [S.MOTTripListItem(**item) for item in items]


@router.post("/admin/trips", response_model=S.MOTTripAdminOut,
             dependencies=[Depends(require_admin)])
def admin_create_trip(body: S.MOTTripCreate, db: Session = Depends(get_db)):
    slug = svc.unique_slug(db, body.slug or body.title)
    cfg = models.MOTTripConfig(slug=slug, title=body.title)
    _apply_write(db, cfg, body)
    db.add(cfg)
    db.commit()
    db.refresh(cfg)
    try:
        from ..utils.mot_translation import regenerate_mot_trip_translations
        regenerate_mot_trip_translations(db, cfg)
    except Exception as exc:
        logger.warning("Auto-translation on create MOT trip %s failed: %s", cfg.id, exc)
    return S.MOTTripAdminOut(**svc.serialize_trip(cfg))


@router.get("/admin/trips/{trip_id}", response_model=S.MOTTripAdminOut,
            dependencies=[Depends(require_admin)])
def admin_get_trip(trip_id: str, lang: Optional[str] = Query(None), db: Session = Depends(get_db)):
    cfg = _cfg_by_id(db, trip_id)
    data = svc.serialize_trip(cfg)
    if lang:
        from ..utils.mot_translation import get_ready_mot_overlay, translate_mot_trip_detail
        overlay = get_ready_mot_overlay(db, cfg.id, lang)
        if overlay:
            data = {**data, **overlay}
        else:
            data = translate_mot_trip_detail(db, data, lang)
    return S.MOTTripAdminOut(**data)


@router.put("/admin/trips/{trip_id}", response_model=S.MOTTripAdminOut,
            dependencies=[Depends(require_admin)])
def admin_update_trip(trip_id: str, body: S.MOTTripUpdate, db: Session = Depends(get_db)):
    cfg = _cfg_by_id(db, trip_id)
    old_slug = cfg.slug
    if body.slug and body.slug != cfg.slug:
        cfg.slug = svc.unique_slug(db, body.slug, exclude_id=cfg.id)
    _apply_write(db, cfg, body)
    db.commit()
    db.refresh(cfg)
    if old_slug and cfg.slug != old_slug:
        # The old /make-your-own-trip/{slug} URL keeps working (client feedback
        # 05/12 C4); never breaks the save (logged on failure).
        from .. import url_redirects
        url_redirects.safe_record_redirect(db, f"/make-your-own-trip/{old_slug}", f"/make-your-own-trip/{cfg.slug}")
        db.refresh(cfg)
    try:
        from ..utils.mot_translation import regenerate_mot_trip_translations
        regenerate_mot_trip_translations(db, cfg)
    except Exception as exc:
        logger.warning("Auto-translation on update MOT trip %s failed: %s", cfg.id, exc)
    return S.MOTTripAdminOut(**svc.serialize_trip(cfg))


@router.delete("/admin/trips/{trip_id}", dependencies=[Depends(require_admin)])
def admin_delete_trip(trip_id: str, db: Session = Depends(get_db)):
    cfg = _cfg_by_id(db, trip_id)
    booked = db.query(models.MOTBooking).filter(models.MOTBooking.config_id == cfg.id).count()
    if booked:
        cfg.status = models.MOTTripStatus.ARCHIVED
        cfg.is_mot_enabled = False
        db.commit()
        return {"archived": True, "reason": "trip has bookings", "id": cfg.id}
    db.delete(cfg)
    db.commit()
    return {"deleted": True, "id": trip_id}


@router.post("/admin/trips/{trip_id}/publish", response_model=S.MOTTripAdminOut,
             dependencies=[Depends(require_admin)])
def admin_publish_trip(trip_id: str, publish: bool = True, db: Session = Depends(get_db)):
    cfg = _cfg_by_id(db, trip_id)
    cfg.status = models.MOTTripStatus.PUBLISHED if publish else models.MOTTripStatus.DRAFT
    if publish:
        cfg.is_mot_enabled = True
    db.commit()
    db.refresh(cfg)
    try:
        from ..utils.mot_translation import regenerate_mot_trip_translations
        regenerate_mot_trip_translations(db, cfg)
    except Exception as exc:
        logger.warning("Auto-translation on publish MOT trip %s failed: %s", cfg.id, exc)
    return S.MOTTripAdminOut(**svc.serialize_trip(cfg))


@router.get("/admin/trips/{trip_id}/translations", dependencies=[Depends(require_admin)])
def get_mot_trip_translations(trip_id: str, db: Session = Depends(get_db)):
    cfg = _cfg_by_id(db, trip_id)
    from ..utils.mot_translation import list_mot_trip_translations
    return {"config_id": cfg.id, "translations": list_mot_trip_translations(db, cfg.id)}


@router.post("/admin/trips/{trip_id}/translations", dependencies=[Depends(require_admin)])
def generate_mot_trip_translations(trip_id: str, db: Session = Depends(get_db)):
    cfg = _cfg_by_id(db, trip_id)
    from ..utils.mot_translation import regenerate_mot_trip_translations
    results = regenerate_mot_trip_translations(db, cfg)
    return {"config_id": cfg.id, "results": results}


@router.put("/admin/trips/{trip_id}/addons", response_model=list[S.MOTAddonOut],
            dependencies=[Depends(require_admin)])
def admin_put_addons(trip_id: str, rows: list[S.MOTAddonIn], db: Session = Depends(get_db)):
    cfg = _cfg_by_id(db, trip_id)
    keep_ids = {r.id for r in rows if r.id}
    for a in list(cfg.addons):
        if a.id not in keep_ids:
            db.delete(a)
    existing = {a.id: a for a in cfg.addons}
    for i, r in enumerate(rows):
        target = existing.get(r.id) if r.id else None
        if not target:
            target = models.MOTTripAddon(config_id=cfg.id)
            db.add(target)
        for k in ("title", "description", "image_url", "price", "currency",
                  "is_default", "max_quantity", "is_active"):
            setattr(target, k, getattr(r, k))
        target.pricing_type = models.AddonPricingType(r.pricing_type)
        target.category = models.AddonCategory(r.category)
        target.sort_order = r.sort_order if r.sort_order is not None else i
    db.commit()
    db.refresh(cfg)
    try:
        from ..utils.mot_translation import regenerate_mot_trip_translations
        regenerate_mot_trip_translations(db, cfg)
    except Exception:
        pass
    return [S.MOTAddonOut(**svc._addon(a)) for a in sorted(cfg.addons, key=lambda x: x.sort_order or 0)]


@router.put("/admin/trips/{trip_id}/itinerary", response_model=list[S.MOTItineraryDayOut],
            dependencies=[Depends(require_admin)])
def admin_put_itinerary(trip_id: str, rows: list[S.MOTItineraryDayIn], db: Session = Depends(get_db)):
    cfg = _cfg_by_id(db, trip_id)
    keep_ids = {r.id for r in rows if r.id}
    for d in list(cfg.itinerary):
        if d.id not in keep_ids:
            db.delete(d)
    existing = {d.id: d for d in cfg.itinerary}
    for r in rows:
        target = existing.get(r.id) if r.id else None
        if not target:
            target = models.MOTItineraryDay(config_id=cfg.id)
            db.add(target)
        target.day_number = r.day_number
        target.title = r.title
        target.body = r.body
        target.image_url = r.image_url
    db.commit()
    db.refresh(cfg)
    try:
        from ..utils.mot_translation import regenerate_mot_trip_translations
        regenerate_mot_trip_translations(db, cfg)
    except Exception:
        pass
    return [S.MOTItineraryDayOut(**svc._day(d)) for d in sorted(cfg.itinerary, key=lambda x: x.day_number or 0)]


@router.put("/admin/trips/{trip_id}/highlights", response_model=list[S.MOTHighlightOut],
            dependencies=[Depends(require_admin)])
def admin_put_highlights(trip_id: str, rows: list[S.MOTHighlightIn], db: Session = Depends(get_db)):
    cfg = _cfg_by_id(db, trip_id)
    keep_ids = {r.id for r in rows if r.id}
    for h in list(cfg.highlights):
        if h.id not in keep_ids:
            db.delete(h)
    existing = {h.id: h for h in cfg.highlights}
    for i, r in enumerate(rows):
        target = existing.get(r.id) if r.id else None
        if not target:
            target = models.MOTHighlight(config_id=cfg.id)
            db.add(target)
        target.sort_order = r.sort_order or i
        target.title = r.title
        target.description = r.description
        target.image_url = r.image_url
    db.commit()
    db.refresh(cfg)
    try:
        from ..utils.mot_translation import regenerate_mot_trip_translations
        regenerate_mot_trip_translations(db, cfg)
    except Exception:
        pass
    return [S.MOTHighlightOut(**svc._hl(h)) for h in sorted(cfg.highlights, key=lambda x: x.sort_order or 0)]


# ════════════════════════════════════════════════════════════════════════
#  ADMIN — MOT bookings / payments (require_admin)
# ════════════════════════════════════════════════════════════════════════
@router.get("/admin/bookings", response_model=S.MOTBookingListResponse,
            dependencies=[Depends(require_admin)])
def admin_list_bookings(
    page: int = Query(1, ge=1), limit: int = Query(20, ge=1, le=100),
    config_id: str | None = None,
    lang: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    q = db.query(models.MOTBooking)
    if config_id:
        q = q.filter(models.MOTBooking.config_id == config_id)
    total = q.count()
    rows = (q.order_by(models.MOTBooking.created_at.desc().nullslast())
              .offset((page - 1) * limit).limit(limit).all())
    items = []
    from ..utils.mot_translation import get_ready_mot_overlay
    for b in rows:
        title = b.config.title if b.config else None
        if lang and b.config:
            overlay = get_ready_mot_overlay(db, b.config.id, lang, list_only=True)
            if overlay and overlay.get("title"):
                title = overlay["title"]
        items.append(S.MOTBookingListItem(
            id=b.id, reference=b.reference,
            trip_title=title,
            customer_name=b.customer_name, customer_email=b.customer_email,
            start_date=b.start_date, num_pax=b.num_pax, currency=b.currency or "EUR",
            grand_total=b.grand_total or 0.0, paid_amount=b.paid_amount or 0.0,
            pending_balance=b.pending_balance or 0.0,
            status=svc._enum_val(b.status, "DRAFT"),
            payment_status=b.payment_status or "pending",
            approval_status=getattr(b, "approval_status", None) or "pending",
            created_at=b.created_at,
        ))
    return S.MOTBookingListResponse(page=page, limit=limit, total=total, items=items)


@router.get("/admin/bookings/{booking_id}", response_model=S.MOTBookingAdminOut,
            dependencies=[Depends(require_admin)])
def admin_get_booking(booking_id: str, db: Session = Depends(get_db)):
    b = db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id).first()
    if not b:
        raise HTTPException(status_code=404, detail="Booking not found")
    return svc.booking_admin_out(db, b)


@router.post("/admin/bookings/{booking_id}/bank-payment/refresh", response_model=S.MOTBookingAdminOut,
             dependencies=[Depends(require_admin)])
def admin_refresh_bank_payment(booking_id: str, db: Session = Depends(get_db)):
    """Re-checks a pay-by-bank booking with Global Payments (e.g. webhook missed)."""
    try:
        svc.confirm_bank_payment(db, booking_id)
    except svc.PricingError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    b = db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id).first()
    return svc.booking_admin_out(db, b)


@router.post("/admin/bookings/{booking_id}/schedule/{row_id}/mark-paid",
             response_model=S.MOTBookingAdminOut, dependencies=[Depends(require_admin)])
def admin_mark_schedule_paid(booking_id: str, row_id: str, db: Session = Depends(get_db)):
    try:
        return svc.mark_schedule_paid(db, booking_id, row_id)
    except svc.PricingError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/admin/bookings/{booking_id}/approve", response_model=S.MOTBookingAdminOut,
             dependencies=[Depends(require_admin)])
def admin_approve_booking(booking_id: str, body: S.MOTBookingApprovalRequest | None = None,
                          db: Session = Depends(get_db)):
    try:
        return svc.set_booking_approval(db, booking_id, True, (body.note if body else None))
    except svc.PricingError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/admin/bookings/{booking_id}/decline", response_model=S.MOTBookingAdminOut,
             dependencies=[Depends(require_admin)])
def admin_decline_booking(booking_id: str, body: S.MOTBookingApprovalRequest | None = None,
                          db: Session = Depends(get_db)):
    try:
        return svc.set_booking_approval(db, booking_id, False, (body.note if body else None))
    except svc.PricingError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/admin/bookings/{booking_id}/schedule/{row_id}/charge",
             response_model=S.MOTBookingAdminOut, dependencies=[Depends(require_admin)])
def admin_charge_schedule_row(booking_id: str, row_id: str, db: Session = Depends(get_db)):
    """Charge one installment now against the customer's saved card (off-session)."""
    booking = db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    row = next((s for s in booking.schedule if s.id == row_id), None)
    if not row:
        raise HTTPException(status_code=404, detail="Schedule row not found")
    ok, msg = svc.charge_schedule_row(db, booking, row)
    if not ok:
        raise HTTPException(status_code=422, detail=f"Charge failed: {msg}")
    db.refresh(booking)
    return svc.booking_admin_out(db, booking)


@router.post("/admin/run-auto-charges", dependencies=[Depends(require_admin)])
def admin_run_auto_charges(grace_days: int = Query(0, ge=0, le=30), db: Session = Depends(get_db)):
    """Sweep every due installment for auto-charge card bookings and collect it.
    Intended to be called once a day by an external scheduler."""
    return svc.run_auto_charges(db, grace_days=grace_days)


@router.post("/admin/run-schedule-reminders", dependencies=[Depends(require_admin)])
def admin_run_schedule_reminders(horizon_days: int = Query(5, ge=0, le=60),
                                 db: Session = Depends(get_db)):
    """Email customers about upcoming / overdue installments (non-auto bookings)."""
    return svc.run_schedule_reminders(db, horizon_days=horizon_days)

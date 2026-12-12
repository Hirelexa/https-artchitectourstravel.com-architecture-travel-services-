import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

import io

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import models
from ...config import settings
from ... import crud as crud_module
from ...crud import TourCRUD, BookingCRUD, PaymentCRUD, InvoiceCRUD
from ...services import PaymentService, PDFService, EmailService
from ...utils.security import hash_password
from ...person_fields import (
    ADDRESS_LIMITS, address_columns, billing_columns, billing_with_fallback, clean, parse_date,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def optional_customer_login(authorization: str | None = Header(None)) -> dict | None:
    """Optional customer login verification for public bookings."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    secret = os.getenv("JWT_SECRET", "super-secret-travel-os-jwt-signing-key-2026")
    algorithm = os.getenv("JWT_ALGORITHM", "HS256")
    try:
        import jwt as pyjwt
        payload = pyjwt.decode(token, secret, algorithms=[algorithm], leeway=300)
        if payload.get("type") == "access" and payload.get("sub"):
            return payload
    except Exception:
        pass
    return None

# Fallback price used only when a trip has no packages configured yet —
# keeps the public booking flow usable while pricing is being set up.
_FALLBACK_PRICE_PER_TRAVELER = 0.0


class PublicParticipant(BaseModel):
    firstName: str
    lastName: str
    email: str | None = None
    passportNumber: str | None = None
    # One-line address (older clients). New clients send the structured
    # address below; each part has its own booking_participants column.
    address: str | None = None
    phone: str | None = None
    dob: str | None = None
    notes: str | None = Field(default=None, max_length=4000)
    # cf261126 contact-data: saved on the lead traveller's contact when sent.
    nationality: str | None = Field(default=None, max_length=120)
    # Form fields 01/12 — one column each in we_travel.booking_participants.
    vatNumber: str | None = Field(default=None, max_length=60)
    addressStreet: str | None = Field(default=None, max_length=200)
    addressNumber: str | None = Field(default=None, max_length=30)
    addressFloor: str | None = Field(default=None, max_length=60)
    postalCode: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)
    province: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, max_length=120)
    preferredLanguage: str | None = Field(default=None, max_length=60)
    dietary: str | None = Field(default=None, max_length=500)

class PublicAddon(BaseModel):
    name: str
    quantity: int
    # Shown by the site; ignored by the server since 07/12 — the price comes from
    # the trip's add-on list (see _price_addons).
    price: float | None = None
    id: str | None = None


_MAX_ADDON_QUANTITY = 100


def _addon_key(name: str | None) -> str:
    return " ".join(str(name or "").lower().split())


def _price_addons(metadata: dict, addons: "list[PublicAddon] | None") -> list[tuple[str, int, float]]:
    """Release readiness 07/12 (P0): the booked add-ons priced from the trip's
    own add-on list (Admin → trip wizard → Add-ons, the list the booking page
    shows) — never from the price the browser sends. Returns (name, quantity,
    unit price) per add-on. An add-on the trip does not offer, a negative
    quantity or more than the add-on's limit is refused (422)."""
    if not addons:
        return []
    offered: dict[str, dict] = {}
    for item in crud_module._wizard_addons_detailed(metadata):
        offered.setdefault(_addon_key(item.get("name")), item)
        if item.get("id"):
            offered.setdefault(f"id:{item['id']}", item)
    lines: dict[str, list] = {}
    for addon in addons:
        if addon.quantity is None or addon.quantity < 0:
            raise HTTPException(status_code=422, detail="Invalid add-on quantity")
        if addon.quantity == 0:
            continue
        item = (offered.get(f"id:{addon.id}") if addon.id else None) or offered.get(_addon_key(addon.name))
        if item is None:
            raise HTTPException(status_code=422, detail=f"The add-on \"{addon.name}\" is not available for this trip.")
        key = str(item.get("id") or _addon_key(item.get("name")))
        line = lines.setdefault(key, [item["name"], 0, float(item.get("price") or 0.0), item.get("limit")])
        line[1] += addon.quantity
    out = []
    for name, quantity, unit_price, limit in lines.values():
        cap = limit if isinstance(limit, int) and limit > 0 else _MAX_ADDON_QUANTITY
        if quantity > cap:
            raise HTTPException(status_code=422, detail=f"At most {cap} × \"{name}\" can be booked.")
        out.append((name, quantity, unit_price))
    return out

class PublicBookingCreate(BaseModel):
    tripSlug: str
    name: str
    email: EmailStr
    phone: str
    # Client feedback 23/11 §10.1: customer fields with their own columns
    # (we_travel.users.first_name / last_name / country) and the customer's
    # comments (we_travel.bookings.notes). Optional for older clients.
    firstName: str | None = Field(default=None, max_length=120)
    lastName: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, max_length=120)
    comments: str | None = Field(default=None, max_length=4000)
    travelers: int = Field(..., gt=0)
    paymentMethod: str
    paymentToken: str | None = None
    # Selected from the trip page's date picker (PublicTourDeparture.tourId / .date).
    # Either can identify the exact departure; when neither matches, we fall back to
    # "first available with capacity" (or auto-create one) so booking never hard-fails.
    tourId: str | None = None
    departureDate: str | None = None  # ISO date, e.g. "2026-11-05"
    customAnswers: dict | None = None
    participants: list[PublicParticipant] | None = None
    addons: list[PublicAddon] | None = None
    paymentAmountType: str = "full"
    # id of one of PublicTourDetail.packages, selected on the "Select Package" step.
    packageId: str | None = None
    discountCode: str | None = None
    # Language of the public site the customer booked from ("en", "es", "fr", ...) —
    # each site frontend sends its own. Shown in the admin Payments page.
    language: str | None = None
    # Sent only by the tours site's booking modal ("4h" | "8h"): tours have no
    # packages and are priced per group from the pricing matrix instead.
    tourDuration: str | None = None
    # "card" when paid through PayPal's card funding source (adds the card fee).
    fundingSource: str | None = None
    # "openbank" / "bank" only — where Global Payments sends customer back after their bank.
    bank_return_url: str | None = None
    # ── Form fields 01/12: every booking / payment form field has a column ──
    # Tours site: the time slot picked on step 1 (we_travel.bookings.tour_schedule / start_time).
    schedule: str | None = Field(default=None, max_length=20)
    startingTime: str | None = Field(default=None, max_length=20)
    # Invoice details (we_travel.bookings.billing_*). When no billing address
    # is sent, the lead traveller's address is used.
    billingName: str | None = Field(default=None, max_length=200)
    billingVatNumber: str | None = Field(default=None, max_length=60)
    billingStreet: str | None = Field(default=None, max_length=200)
    billingNumber: str | None = Field(default=None, max_length=30)
    billingFloor: str | None = Field(default=None, max_length=60)
    billingPostalCode: str | None = Field(default=None, max_length=20)
    billingCity: str | None = Field(default=None, max_length=120)
    billingProvince: str | None = Field(default=None, max_length=120)
    billingCountry: str | None = Field(default=None, max_length=120)
    # Tours site: passport / ID of the person booking (lead participant row).
    passportNumber: str | None = Field(default=None, max_length=40)
    # Consents ticked on the form (None = older client without the checkbox).
    termsAccepted: bool | None = None
    privacyConsent: bool | None = None
    subscribeNewsletter: bool | None = None


_LANG_CODE_RE = re.compile(r"^[a-z]{2,3}(-[a-z0-9]{2,8})?$")


# cf261126 contact-data: site language code -> contact language name.
_BOOKING_LANGUAGE_NAMES = {
    "en": "English", "es": "Spanish", "fr": "French", "pt": "Portuguese", "ca": "Catalan", "it": "Italian",
}


def _normalize_language(value: str | None) -> str | None:
    """Lower-cased ISO-style language code, or None if it doesn't look like one."""
    code = (value or "").strip().lower()
    return code if _LANG_CODE_RE.match(code) else None


class PublicBookingResponse(BaseModel):
    id: str
    status: str
    message: str
    clientSecret: str | None = None
    paymentIntentId: str | None = None
    paypalOrderId: str | None = None
    bank_redirect_url: str | None = None
    bank_transaction_id: str | None = None
    bank_return_reachable: bool | None = None
    payment_status: str | None = None
    currency: str | None = "EUR"
    grand_total: float | None = None
    due_now: float | None = None
    pending_balance: float | None = None
    reference: str | None = None


class PublicPaymentConfirm(BaseModel):
    paymentIntentId: str | None = None
    orderId: str | None = None


def _get_or_create_tour(db: Session, trip: models.Trip, travelers: int, tour_id: str | None, departure_date: str | None) -> models.Tour:
    if tour_id:
        for tour in trip.tours:
            if tour.id == tour_id:
                return tour
    if departure_date:
        for tour in trip.tours:
            if tour.departure_date and tour.departure_date.date().isoformat() == departure_date:
                return tour

    for tour in trip.tours:
        if tour.status == "scheduled" and (tour.available_slots - tour.booked_slots) >= travelers:
            return tour

    departure = trip.start_date or (datetime.utcnow() + timedelta(days=30))
    ret = trip.end_date or (departure + timedelta(days=trip.duration_days or 7))
    return TourCRUD.create(db, {
        "trip_id": trip.id,
        "departure_date": departure,
        "return_date": ret,
        "status": "scheduled",
        "available_slots": trip.max_pax or 20,
        "booked_slots": 0,
    })


def _get_or_create_guest(
    db: Session,
    name: str,
    email: str,
    *,
    first_name: str | None = None,
    last_name: str | None = None,
    phone: str | None = None,
    country: str | None = None,
) -> models.User:
    """Customer record for a public booking (§10.1). Existing customers keep
    their data; only empty columns are filled in from the booking form."""
    # Unique 02/12: case-insensitive like uq_we_travel_users_email_ci, so a
    # returning customer typing "Ana@X.com" reuses their account (no duplicate).
    user = crud_module.UserCRUD.get_by_email(db, email)
    if user:
        changed = False
        for attr, value in (("first_name", first_name), ("last_name", last_name), ("phone", phone), ("country", country), ("full_name", name)):
            if value and not getattr(user, attr, None):
                setattr(user, attr, value)
                changed = True
        if changed:
            db.commit()
            db.refresh(user)
        return user
    user = models.User(
        email=email,
        hashed_password=hash_password(secrets.token_urlsafe(24)),
        full_name=name,
        first_name=first_name,
        last_name=last_name,
        phone=phone,
        country=country,
        role=models.UserRole.CUSTOMER,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _price_per_traveler(trip: models.Trip) -> float:
    prices = [p.price for p in trip.packages if p.price is not None]
    return min(prices) if prices else _FALLBACK_PRICE_PER_TRAVELER


_SPANISH_TOUR_CITIES = ("barcelona", "madrid", "seville", "valencia", "bilbao")
_TOUR_AUDIO_PER_TRAVELER = 6.0  # audio system, groups of 20+
_TOUR_CARD_FEE_RATE = 0.022


def _tour_matrix_total(trip: models.Trip, travelers: int, duration: str, card: bool) -> float:
    """Group price for a tour booked from the tours site. Mirrors the price the
    TourBookingModal shows (Spain matrix tiers, 21% VAT for Spanish cities, audio
    add-on, card fee) so the PayPal order matches what the customer confirmed."""
    from ...pricing_matrix import OFFICIAL_PRICING_MATRIX
    if travelers <= 4:
        tier = "1-4"
    elif travelers <= 9:
        tier = "5-9"
    elif travelers <= 19:
        tier = "10-19"
    elif travelers <= 29:
        tier = "20-29"
    else:
        tier = "30-40"
    subtotal = OFFICIAL_PRICING_MATRIX["spain"]["tiers"][tier][duration]
    if travelers >= 20:
        subtotal += travelers * _TOUR_AUDIO_PER_TRAVELER
    city = (trip.destination or "").lower()
    vat_rate = 21.0 if "spain" in city or any(c in city for c in _SPANISH_TOUR_CITIES) else 0.0
    fee = subtotal * _TOUR_CARD_FEE_RATE if card else 0.0
    return round(subtotal + subtotal * vat_rate / 100 + fee, 2)


# Used only when a booking has no package selected/matched — keeps older trips
# (or a malformed packageId) bookable instead of hard-failing.
from ...booking_window import FALLBACK_DEPOSIT_PER_TRAVELER as _FALLBACK_DEPOSIT_PER_TRAVELER  # noqa: E402


def _participant_row(p: PublicParticipant) -> dict:
    """booking_participants columns for one traveller of the booking form."""
    address = address_columns(p)
    if not address["address_street"] and p.address:
        # Older clients send the whole address as one line.
        address["address_street"] = clean(p.address, 200)
    return {
        "first_name": p.firstName.strip(),
        "last_name": p.lastName.strip(),
        "email": clean(p.email, 255),
        "phone": clean(p.phone, 60),
        "passport_number": clean(p.passportNumber, 40),
        "dob": parse_date(p.dob),
        "nationality": clean(p.nationality, 120),
        "vat_number": clean(p.vatNumber, 60),
        **address,
        "preferred_language": clean(p.preferredLanguage, 60),
        "notes": clean(p.notes, 4000),
        "dietary": clean(p.dietary, 500),
    }


def _find_bookable_trip(db: Session, ref: str) -> models.Trip | None:
    """Trip a public booking refers to: its slug, its id, or a site slug that
    contains the trip slug/id (the Tours site builds "title-id" when a trip has
    no slug). Drafts are never bookable."""
    ref = str(ref or "").strip()
    if not ref:
        return None
    trip = db.query(models.Trip).filter(models.Trip.slug == ref).first()
    if not trip:
        trip = db.query(models.Trip).filter(models.Trip.id == ref).first()
    if not trip:
        for t in db.query(models.Trip).all():
            if str(t.id) == ref or (t.slug and t.slug in ref):
                trip = t
                break
    if not trip or trip.status == models.TripStatus.DRAFT:
        return None
    return trip


def _bank_webhook_base() -> str:
    """Public API origin for the pay-by-bank status webhook: the dev tunnel when
    set, else APP_URL (public_urls). https://localhost is GP's accepted
    placeholder when neither is configured (no webhook; the return page still
    confirms the payment server-side)."""
    from ...public_urls import api_base

    return (settings.BANK_PAY_WEBHOOK_BASE_URL or api_base() or "https://localhost:8000").rstrip("/")


_DATE_REFUSALS = {
    "closed": ("date_closed", "This date is no longer available for this tour. Please choose another date."),
    "not_scheduled": ("date_unavailable", "This tour does not run on the selected date. Please choose another date."),
    "not_operating": ("date_unavailable", "This tour does not run on the selected date. Please choose another date."),
}


def _ensure_tour_date_open(trip_meta: dict, departure_date: str) -> None:
    from ...tour_availability import day_status, parse_day
    from ...next_departures import company_today

    day = parse_day(departure_date)
    if day is None:
        return
    # lead_days=0: the advance-notice rule is checked (and worded) separately.
    status = day_status(trip_meta, day, company_today(), lead_days=0)
    if status in _DATE_REFUSALS:
        code, message = _DATE_REFUSALS[status]
        raise HTTPException(status_code=409, detail={"code": code, "message": message, "date": day.isoformat()})


@router.get("/availability/{trip_ref}")
def get_tour_availability(trip_ref: str, db: Session = Depends(get_db)):
    """Booking calendar rules of a tour, never cached (client feedback 04/12):
    the Tours site booking modal reads them when it opens, so a date the admin
    closes or opens shows up at once instead of after the site's catalogue cache
    expires. Same rules as app/tour_availability.py."""
    from fastapi.responses import JSONResponse
    from ...tour_availability import public_rules
    from ...next_departures import company_today

    trip = _find_bookable_trip(db, trip_ref)
    if not trip:
        return JSONResponse(status_code=404, content={"detail": "Trip not found"})
    rules = public_rules(crud_module._parse_trip_metadata(trip), company_today())
    return JSONResponse(content=rules, headers={"Cache-Control": "no-store"})


@router.post("", response_model=PublicBookingResponse, status_code=201)
def create_public_booking(
    data: PublicBookingCreate,
    db: Session = Depends(get_db),
    current_user: dict | None = Depends(optional_customer_login),
):
    # Admin → Payments → Payment methods (client feedback 26/11): a method that is
    # switched off is refused before anything is saved.
    from ...payment_method_guard import ensure_enabled
    ensure_enabled(db, data.paymentMethod)

    trip = _find_bookable_trip(db, data.tripSlug)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    # Platform tests 25/11: Catalogue trips (no dates, no prices) are offered on
    # request only — never bookable online, whatever the client sends. Checked
    # before _get_or_create_tour(), which would otherwise create a departure.
    # City tours (tripType "tour", 4h/8h bookings) keep their own rules.
    trip_meta = crud_module._parse_trip_metadata(trip)
    is_tour_booking = (str(trip_meta.get("tripType") or "").lower() == "tour") or data.tourDuration in ("4h", "8h")
    if not is_tour_booking and crud_module.trip_type_of(trip, trip_meta) == "catalogue":
        raise HTTPException(
            status_code=409,
            detail="This trip is offered on request and cannot be booked online. Please send us an enquiry.",
        )

    # Client feedback 04/12: the tour's booking calendar (Manage Tour → Dates &
    # Schedule) — a date closed by the admin, or not offered by the weekly days /
    # departure list, is refused even if the page the visitor booked from was
    # stale. The advance-notice rule keeps its own 400 below.
    if is_tour_booking and data.departureDate:
        _ensure_tour_date_open(trip_meta, data.departureDate)

    tour = _get_or_create_tour(db, trip, data.travelers, data.tourId, data.departureDate)

    # Minimum booking advance: trips use their booking policy (wizard → Booking
    # policy, else Site settings → Booking defaults, 90 days); city tours keep
    # the previous 20 days.
    if is_tour_booking:
        lead_days = 20
    else:
        try:
            lead_days = int(crud_module.trip_booking_policy(trip_meta, db).get("bookingLeadDays") or 0)
        except Exception:
            lead_days = 90
    # QA 12/12 #4: one rule with the website (booking_window): today in
    # Europe/Madrid, closed from the day after departure − lead days.
    from ...booking_window import closes_on as _closes_on, is_closed as _is_closed
    from ...next_departures import company_today
    today_date = company_today()
    min_advance_date = today_date + timedelta(days=lead_days)
    dep_date_to_check = None
    if data.departureDate:
        try:
            dep_date_to_check = datetime.fromisoformat(data.departureDate.replace("Z", "+00:00")).date()
        except Exception:
            try:
                dep_date_to_check = datetime.strptime(data.departureDate[:10], "%Y-%m-%d").date()
            except Exception:
                pass
    elif tour and tour.departure_date:
        dep_date_to_check = (
            tour.departure_date.date()
            if isinstance(tour.departure_date, datetime)
            else tour.departure_date
        )

    if dep_date_to_check and _is_closed(dep_date_to_check, lead_days, today_date):
        closed_on = _closes_on(dep_date_to_check, lead_days)
        raise HTTPException(
            status_code=400,
            detail=(
                f"Online booking for this departure closed on {closed_on.strftime('%d/%m/%Y')} "
                f"({lead_days} days before departure). Please contact us to check availability."
            )
        )

    if (tour.available_slots - tour.booked_slots) < data.travelers:
        raise HTTPException(status_code=400, detail="Not enough slots available for this departure")

    # Resolve the selected package (from Trip.trip_metadata.packages, or a legacy
    # real TripPackage row) — drives per-traveler price and the deposit schedule
    # instead of the trip-wide min() price / hardcoded €500 deposit.
    metadata = crud_module._parse_trip_metadata(trip)
    package = crud_module.find_metadata_package(trip, metadata, data.packageId)

    # Calculate base price and add-ons
    if not package and data.tourDuration in ("4h", "8h"):
        base_price = _tour_matrix_total(trip, data.travelers, data.tourDuration, data.fundingSource == "card")
    else:
        price_per_traveler = package["price"] if package else _price_per_traveler(trip)
        base_price = price_per_traveler * data.travelers
    addon_lines = _price_addons(metadata, data.addons)
    addons_total = round(sum(quantity * unit_price for _, quantity, unit_price in addon_lines), 2)

    total_price = round(base_price + addons_total, 2)

    # Discount code -- global (trip_id NULL) or scoped to this exact trip. Invalid/
    # expired/exhausted codes fail the whole booking rather than silently charging
    # full price, so a customer never pays more than the price they were quoted.
    discount = None
    if data.discountCode:
        discount = crud_module.DiscountCRUD.get_applicable(db, data.discountCode, trip.id)
        if not discount:
            raise HTTPException(status_code=400, detail="Invalid discount code")
        error = crud_module.DiscountCRUD.check_validity(discount, tour.departure_date)
        if error:
            raise HTTPException(status_code=400, detail=error)
        if discount.type == "percent":
            total_price = round(total_price * (1 - discount.value / 100), 2)
        else:
            total_price = round(max(0.0, total_price - discount.value), 2)

    # Calculate deposit vs full payment — from the selected package's configured
    # deposit when available, otherwise the fallback flat rate.
    deposit_per_traveler = (
        package.get("depositAmount") if package and package.get("depositAmount") else _FALLBACK_DEPOSIT_PER_TRAVELER
    )
    deposit_required = deposit_per_traveler * data.travelers
    if deposit_required > total_price:
        deposit_required = total_price

    package_row = crud_module.get_or_create_package_row(db, trip, package) if package else None

    amount_to_pay = total_price
    # QA 12/12 #4: no deposit once the balance would already be due — the whole
    # amount is due now (the website hides the deposit option in that case).
    from ...booking_window import deposit_allowed as _deposit_allowed
    from ...site_settings import balance_due_days as _balance_due_days
    if data.paymentAmountType == "deposit" and dep_date_to_check and not _deposit_allowed(
        dep_date_to_check, _balance_due_days(db), today_date
    ):
        data.paymentAmountType = "full"
    if data.paymentAmountType == "deposit":
        amount_to_pay = deposit_required

    # PayPal: create the order BEFORE saving anything. If PayPal can't be reached the
    # customer gets a clear, retryable error and nothing is left behind — no orphan
    # booking, no departure slot consumed, no duplicate on retry.
    paypal_order_id = None
    if data.paymentMethod == "paypal" and amount_to_pay <= 0:
        # No price could be worked out for this trip — refuse rather than saving a
        # €0 "paid" booking with no PayPal order behind it.
        raise HTTPException(status_code=400, detail="This trip has no price configured yet. Please choose bank transfer or contact us.")
    if data.paymentMethod == "paypal":
        if not settings.PAYPAL_CLIENT_ID:
            raise HTTPException(status_code=503, detail="PayPal payments are not available right now. Please choose another payment method.")
        from ...integrations.paypal import PayPalClient, PayPalUnavailableError
        try:
            paypal_order_id = PayPalClient.create_order(amount=amount_to_pay, currency="EUR")["order_id"]
        except PayPalUnavailableError:
            raise HTTPException(status_code=503, detail="We could not reach PayPal. Please try again in a moment.")
        except Exception as paypal_err:
            logger.exception("PayPal order creation was rejected for trip %s: %s", trip.slug, paypal_err)
            raise HTTPException(status_code=502, detail="We could not start the PayPal payment. Please try again or choose another payment method.")

    first_name = (data.firstName or "").strip() or None
    last_name = (data.lastName or "").strip() or None
    if not first_name and data.name:
        parts = data.name.strip().split(None, 1)
        first_name = parts[0] if parts else None
        last_name = last_name or (parts[1] if len(parts) > 1 else None)
    guest = _get_or_create_guest(
        db, data.name, data.email,
        first_name=first_name, last_name=last_name,
        phone=(data.phone or "").strip() or None,
        country=(data.country or "").strip() or None,
    )

    booking_notes = f"Public site booking · {data.phone} · {data.travelers} traveler(s)"
    if data.country:
        booking_notes += f" · {data.country.strip()}"
    if data.comments and data.comments.strip():
        booking_notes += "\n\nCustomer comments:\n" + data.comments.strip()
    if data.customAnswers:
        answers_str = "\n".join(f"- {k}: {v}" for k, v in data.customAnswers.items() if v)
        if answers_str:
            booking_notes += f"\n\nCustom Answers:\n{answers_str}"

    # ── Form fields 01/12: every field of the booking form has its own column ──
    participant_rows = [_participant_row(p) for p in (data.participants or [])]
    buyer_email = (data.email or "").strip().lower()
    lead_index = next(
        (i for i, row in enumerate(participant_rows) if (row.get("email") or "").strip().lower() == buyer_email),
        0,
    )
    if not participant_rows:
        # Tours bookings (and older clients) send no participants: the person
        # who booked is recorded as the lead participant.
        participant_rows = [{
            "first_name": first_name or data.name,
            "last_name": last_name or "",
            "email": data.email,
            "phone": clean(data.phone, 60),
            "passport_number": clean(data.passportNumber, 40),
            "vat_number": clean(data.billingVatNumber, 60),
            "country": clean(data.country, 120),
            "notes": None,
        }]
        lead_index = 0
    for i, row in enumerate(participant_rows):
        row["is_lead"] = i == lead_index
    lead_row = participant_rows[lead_index]
    billing = billing_with_fallback(
        billing_columns(data),
        {k: lead_row.get(k) for k in ADDRESS_LIMITS},
        lead_name=" ".join(v for v in (lead_row.get("first_name"), lead_row.get("last_name")) if v) or data.name,
        lead_vat=lead_row.get("vat_number"),
    )
    now = datetime.now(timezone.utc)

    booking = BookingCRUD.create(db, {
        "tour_id": tour.id,
        "customer_id": guest.id,
        "package_id": package_row.id if package_row else None,
        "total_price": total_price,
        "deposit_paid": 0.0,
        "balance_due": total_price,
        "notes": booking_notes,
        "discount_id": discount.id if discount else None,
        "source_language": _normalize_language(data.language),
        # Requested number of travellers; balance_due_date is filled in by
        # BookingCRUD.create from the departure (client feedback 26/11).
        "pax_count": data.travelers,
        # Form fields 01/12
        "departure_date": parse_date(data.departureDate) or parse_date(tour.departure_date),
        "tour_schedule": clean(data.schedule, 20),
        "start_time": clean(data.startingTime, 20),
        "tour_duration": data.tourDuration if data.tourDuration in ("4h", "8h") else None,
        "payment_amount_type": "deposit" if data.paymentAmountType == "deposit" else "full",
        "payment_method": clean(data.paymentMethod, 30),
        "contact_first_name": clean(first_name, 120),
        "contact_last_name": clean(last_name, 120),
        "contact_email": clean(data.email, 255),
        "contact_phone": clean(data.phone, 60),
        "contact_country": clean(data.country, 120),
        "customer_comments": clean(data.comments, 4000),
        **billing,
        "terms_accepted_at": now if data.termsAccepted else None,
        "privacy_consent_at": now if data.privacyConsent else None,
        "newsletter_opt_in": data.subscribeNewsletter,
    })
    if discount:
        crud_module.DiscountCRUD.increment_usage(db, discount)

    # Add participants — booking-level add-ons are attached to every participant so
    # admin's Manage Trip participants table (which reads BookingParticipant.extra_data)
    # shows what was purchased instead of always rendering "—".
    addon_names = [name for name, _, _ in addon_lines]
    for row in participant_rows:
        BookingCRUD.add_participant(db, booking.id, {**row, "addons": addon_names})

    # One row per add-on with its quantity and unit price (form fields 01/12).
    for name, quantity, unit_price in addon_lines:
        db.add(models.BookingAddon(
            booking_id=booking.id,
            name=name[:200],
            quantity=quantity,
            unit_price=unit_price,
            line_total=round(unit_price * quantity, 2),
        ))
    db.commit()

    # Record the payment intent amount
    payment = PaymentCRUD.create(db, {
        "booking_id": booking.id,
        "amount": amount_to_pay,
        "currency": "EUR",
        "method": data.paymentMethod,
        "status": "pending",
        "provider_ref": paypal_order_id or data.paymentToken,
        "customer_name": data.name,
        "customer_email": data.email,
    })

    InvoiceCRUD.create(db, booking.id, number=f"INV-{booking.id[:8].upper()}")

    client_secret = None
    payment_intent_id = None
    if data.paymentMethod == "card" and settings.STRIPE_SECRET_KEY and amount_to_pay > 0:
        try:
            from ...integrations.stripe import StripeClient
            result = StripeClient.create_payment_intent(
                amount_cents=int(round(amount_to_pay * 100)),
                currency="eur",
                metadata={"booking_id": booking.id, "trip_slug": trip.slug},
                receipt_email=data.email,
            )
            client_secret = result["client_secret"]
            payment_intent_id = result["payment_intent_id"]
            payment.stripe_payment_intent_id = payment_intent_id
            payment.provider_ref = payment_intent_id
            db.commit()
        except Exception as stripe_err:
            # Booking is still recorded as pending so it isn't lost — the card
            # payment can be retried or collected manually from the CRM.
            print("Stripe PaymentIntent creation failed:", stripe_err)

    tour.booked_slots += data.travelers

    # Update booked slots for the selected date in trip_metadata.departures
    if trip and trip.trip_metadata:
        try:
            import json
            meta = json.loads(trip.trip_metadata) if isinstance(trip.trip_metadata, str) else dict(trip.trip_metadata)
            departures = meta.get("departures", [])
            dep_updated = False
            target_date = data.departureDate
            if not target_date and tour.departure_date:
                target_date = tour.departure_date.date().isoformat()
            
            if target_date:
                target_str = str(target_date).strip()
                candidates = {target_str}
                if "-" in target_str:
                    parts = target_str.split("-")
                    if len(parts) == 3:
                        y, m, d = parts[0], parts[1].zfill(2), parts[2].zfill(2)
                        candidates.add(f"{y}-{m}-{d}")
                        candidates.add(f"{int(m)}/{int(d)}/{y}")
                        candidates.add(f"{m}/{d}/{y}")
                elif "/" in target_str:
                    parts = target_str.split("/")
                    if len(parts) == 3:
                        m, d, y = parts[0].zfill(2), parts[1].zfill(2), parts[2]
                        candidates.add(f"{y}-{m}-{d}")
                        candidates.add(f"{int(m)}/{int(d)}/{y}")
                        candidates.add(f"{m}/{d}/{y}")

                for dep in departures:
                    dep_date = str(dep.get("date") or "").strip()
                    if not dep_date:
                        continue
                    dep_candidates = {dep_date}
                    if "-" in dep_date:
                        parts = dep_date.split("-")
                        if len(parts) == 3:
                            y, m, d = parts[0], parts[1].zfill(2), parts[2].zfill(2)
                            dep_candidates.add(f"{y}-{m}-{d}")
                            dep_candidates.add(f"{int(m)}/{int(d)}/{y}")
                            dep_candidates.add(f"{m}/{d}/{y}")
                    elif "/" in dep_date:
                        parts = dep_date.split("/")
                        if len(parts) == 3:
                            m, d, y = parts[0].zfill(2), parts[1].zfill(2), parts[2]
                            dep_candidates.add(f"{y}-{m}-{d}")
                            dep_candidates.add(f"{int(m)}/{int(d)}/{y}")
                            dep_candidates.add(f"{m}/{d}/{y}")

                    if candidates.intersection(dep_candidates):
                        dep["booked"] = (dep.get("booked") or 0) + data.travelers
                        dep_updated = True
                        break
            
            if dep_updated:
                meta["departures"] = departures
                trip.trip_metadata = json.dumps(meta)
        except Exception as meta_err:
            print("Failed to update trip_metadata departures booked slots:", meta_err)

    db.commit()
    db.refresh(tour)
    db.refresh(trip)

    try:
        from ...realtime.bus import publish_local
        publish_local("trip.updated", {"id": trip.id})
    except Exception:
        pass

    # ── Contact identity ──
    # Resolve/create the contact via the same shared function trip-service's
    # inquiry/newsletter endpoints use (backend/brevo_services/app/identity.py),
    # instead of this endpoint's own separate copy of the upsert logic. This
    # also creates the linked brevo.contacts marketing record, which booking
    # creation never used to touch at all.
    #
    # NOTE: this only resolves/creates the contact as a LEAD (identity.py
    # never sets CUSTOMER). The CUSTOMER transition used to happen right here,
    # before payment was ever confirmed — that timing bug is fixed as of this
    # step: PaymentService.confirm_payment_intent / handle_stripe_webhook in
    # services.py now do it, only once payment actually succeeds.
    try:
        from backend.brevo_services.app.identity import resolve_or_create_contact

        name_parts = data.name.strip().split(None, 1)
        first_name = (data.firstName or "").strip() or (name_parts[0] if name_parts else "Guest")
        last_name = (data.lastName or "").strip() or (name_parts[1] if len(name_parts) > 1 else "")

        subscribed = bool(data.subscribeNewsletter)
        resolved = resolve_or_create_contact(
            db,
            data.email,
            first_name=first_name,
            last_name=last_name,
            phone=(data.phone or "").strip() or None,
            source="Website Booking",
            # GDPR: marketing consent only when the form's newsletter box was ticked.
            marketing_opt_in=subscribed,
            consent_source="Website Booking" if subscribed else None,
        )

        # cf261126 contact-data (B5): the booking form's personal data goes on
        # the contact too, merged (blanks never wipe existing values). The
        # booking comments stay on the booking only.
        try:
            from backend.brevo_services.app.identity import save_form_data

            with db.begin_nested():  # a failure here never touches the booking
                save_form_data(db, resolved.contact, {
                    "country": lead_row.get("country") or data.country,
                    "address": lead_row.get("address_street"),
                    "address_number": lead_row.get("address_number"),
                    "address_floor": lead_row.get("address_floor"),
                    "postal_code": lead_row.get("postal_code"),
                    "city": lead_row.get("city"),
                    "province": lead_row.get("province"),
                    "date_of_birth": lead_row.get("dob").isoformat() if lead_row.get("dob") else None,
                    "nationality": lead_row.get("nationality"),
                    "passport_number": lead_row.get("passport_number"),
                    "vat_number": billing.get("billing_vat_number") or lead_row.get("vat_number"),
                }, source="Website Booking", keep_unknown=False, context="Website Booking")
                # The site language only fills an empty language (contacts store
                # language names, e.g. "Spanish", not site codes).
                site_language = _BOOKING_LANGUAGE_NAMES.get((_normalize_language(data.language) or "")[:2])
                if site_language and not resolved.contact.language:
                    resolved.contact.language = site_language
        except Exception as fields_err:  # noqa: BLE001 - never block the booking
            print("Booking contact fields not saved:", fields_err)

        from backend.brevo_services.app import automation_bus, models as brevo_models
        automation_bus.emit(db, brevo_models.AutomationTriggerType.BOOKING_CREATED, resolved.contact.id)
    except Exception as contact_err:
        db.rollback()
        print("Contact identity resolution failed (Booking):", contact_err)

    # ── CRM opportunity (platform tests 25/11 §3.4): attach the booking to the
    # contact's open opportunity for this trip, or create one; idempotent. ──
    from ...crm_links import safe_sync_booking
    safe_sync_booking(db, booking.id, source="Website booking")

    # ── Global Payments Open Banking (Pay by Bank) ──
    # Only "openbank" starts a Global Payments session. "bank" is the manual wire
    # transfer (bank details from Admin → Payment methods), even when a site sends
    # a return URL along with it.
    bank_redirect_url = None
    bank_transaction_id = None
    bank_return_reachable = None
    if data.paymentMethod == "openbank" and data.bank_return_url and amount_to_pay > 0:
        try:
            from ...integrations.globalpay_openbanking import GlobalPayOpenBankingClient
            from ...mot_service import _validate_return_url, _bridge_return_url, _with_query
            ret_url = _with_query(_validate_return_url(data.bank_return_url), bank_booking=booking.id)
            bridged = _bridge_return_url(ret_url)
            ret_url = bridged or ret_url
            base = _bank_webhook_base()
            status_url = f"{base}/we-travel/api/v1/mot/public/bank-payment/webhook"
            ref_str = f"BK-{booking.id[:8].upper()}"
            bank_txn = GlobalPayOpenBankingClient.create_bank_payment(
                amount=amount_to_pay,
                currency="EUR",
                reference=f"{ref_str}-{secrets.token_hex(4)}",
                remittance=ref_str,
                payer_name=data.name,
                return_url=ret_url,
                status_url=status_url,
            )
            bank_redirect_url = bank_txn["redirect_url"]
            bank_transaction_id = bank_txn["transaction_id"]
            bank_return_reachable = bool(bridged) or ret_url.startswith("https://")
            payment.provider_ref = bank_transaction_id
            db.commit()
        except Exception as bank_err:
            logger.error("Public bank payment creation failed for booking %s: %s", booking.id, bank_err)

    return {
        "id": booking.id,
        "status": "received",
        "message": "Booking request received.",
        "clientSecret": client_secret,
        "paymentIntentId": payment_intent_id,
        "paypalOrderId": paypal_order_id,
        "bank_redirect_url": bank_redirect_url,
        "bank_transaction_id": bank_transaction_id,
        "bank_return_reachable": bank_return_reachable,
        "payment_status": "pending_payment" if bank_redirect_url else "pending",
        "currency": "EUR",
        "grand_total": booking.total_price,
        "due_now": amount_to_pay,
        "pending_balance": booking.balance_due,
        "reference": f"BK-{booking.id[:8].upper()}",
    }


def sync_public_bank_payment(db: Session, booking_id: str):
    booking = db.query(models.Booking).filter(models.Booking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    payment = db.query(models.Payment).filter(models.Payment.booking_id == booking.id).first()
    ref = f"BK-{booking.id[:8].upper()}"

    if (booking.deposit_paid and booking.deposit_paid > 0) or (payment and payment.status == "completed"):
        return {
            "id": booking.id,
            "reference": ref,
            "status": "confirmed",
            "payment_status": "paid",
            "currency": "EUR",
            "grand_total": booking.total_price,
            "due_now": payment.amount if payment else booking.total_price,
            "paid_amount": booking.deposit_paid or booking.total_price,
            "pending_balance": max(0.0, (booking.total_price or 0.0) - (booking.deposit_paid or 0.0)),
        }

    if not payment or not payment.provider_ref:
        return {
            "id": booking.id,
            "reference": ref,
            "status": "received",
            "payment_status": "pending_payment",
            "currency": "EUR",
            "grand_total": booking.total_price,
            "due_now": payment.amount if payment else booking.total_price,
            "paid_amount": booking.deposit_paid or 0.0,
            "pending_balance": booking.balance_due or booking.total_price,
        }

    from ...integrations.globalpay_openbanking import GlobalPayOpenBankingClient, normalize_status
    try:
        txn = GlobalPayOpenBankingClient.get_transaction(payment.provider_ref)
    except Exception as exc:
        logger.error("Public bank payment status lookup failed (%s / %s): %s", booking.id, payment.provider_ref, exc)
        raise HTTPException(status_code=502, detail="Could not check bank payment status. Please try again.")

    outcome = normalize_status(txn)
    if outcome == "paid":
        payment.status = "completed"
        if payment.paid_at is None:
            from datetime import timezone as _tz
            payment.paid_at = datetime.now(_tz.utc)
        booking.status = models.BookingStatus.CONFIRMED
        booking.deposit_paid = payment.amount
        booking.balance_due = max(0.0, (booking.total_price or 0.0) - payment.amount)
        db.commit()
        db.refresh(booking)
        try:
            EmailService.send_booking_confirmation(db, booking.id)
            EmailService.send_payment_receipt(db, payment.id)
            EmailService.send_invoice(db, booking.id)
        except Exception as email_err:
            logger.warning("Error dispatching emails for bank payment on booking %s: %s", booking.id, email_err)
        # CRM: the opportunity for this booking moves to "Booked" (platform tests 25/11 §3.4).
        from ...crm_links import safe_sync_booking
        safe_sync_booking(db, booking.id)
        return {
            "id": booking.id,
            "reference": ref,
            "status": "confirmed",
            "payment_status": "paid",
            "currency": "EUR",
            "grand_total": booking.total_price,
            "due_now": payment.amount,
            "paid_amount": booking.deposit_paid,
            "pending_balance": booking.balance_due,
        }
    elif outcome == "failed":
        payment.status = "failed"
        db.commit()
        return {
            "id": booking.id,
            "reference": ref,
            "status": "received",
            "payment_status": "failed",
            "currency": "EUR",
            "grand_total": booking.total_price,
            "due_now": payment.amount,
            "paid_amount": 0.0,
            "pending_balance": booking.total_price,
        }

    return {
        "id": booking.id,
        "reference": ref,
        "status": "received",
        "payment_status": "pending_payment",
        "currency": "EUR",
        "grand_total": booking.total_price,
        "due_now": payment.amount,
        "paid_amount": 0.0,
        "pending_balance": booking.total_price,
    }


def retry_public_bank_payment(db: Session, booking_id: str, bank_return_url: str):
    booking = db.query(models.Booking).filter(models.Booking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    payment = db.query(models.Payment).filter(models.Payment.booking_id == booking.id).first()
    amount = payment.amount if payment else booking.total_price

    from ...payment_method_guard import ensure_enabled
    ensure_enabled(db, "openbank")

    from ...integrations.globalpay_openbanking import GlobalPayOpenBankingClient
    from ...mot_service import _validate_return_url, _bridge_return_url, _with_query
    ret_url = _with_query(_validate_return_url(bank_return_url), bank_booking=booking.id)
    bridged = _bridge_return_url(ret_url)
    ret_url = bridged or ret_url
    base = _bank_webhook_base()
    status_url = f"{base}/we-travel/api/v1/mot/public/bank-payment/webhook"
    ref_str = f"BK-{booking.id[:8].upper()}"

    txn = GlobalPayOpenBankingClient.create_bank_payment(
        amount=amount,
        currency="EUR",
        reference=f"{ref_str}-{secrets.token_hex(4)}",
        remittance=ref_str,
        payer_name=booking.customer.full_name if booking.customer else "Guest",
        return_url=ret_url,
        status_url=status_url,
    )
    if payment:
        payment.provider_ref = txn["transaction_id"]
        payment.status = "pending"
    db.commit()

    return {
        "bank_transaction_id": txn["transaction_id"],
        "bank_redirect_url": txn["redirect_url"],
        "bank_return_reachable": bool(bridged) or ret_url.startswith("https://"),
    }


def sync_public_bank_payment_by_txn(db: Session, txn_id: str) -> bool:
    payment = db.query(models.Payment).filter(models.Payment.provider_ref == txn_id).first()
    if not payment:
        return False
    try:
        sync_public_bank_payment(db, payment.booking_id)
        return True
    except Exception:
        return False


class PublicBankRetry(BaseModel):
    bank_return_url: str


@router.post("/{booking_id}/bank-status")
def public_bank_payment_status(booking_id: str, db: Session = Depends(get_db)):
    return sync_public_bank_payment(db, booking_id)


@router.post("/{booking_id}/bank-retry")
def public_bank_payment_retry(booking_id: str, data: PublicBankRetry, db: Session = Depends(get_db)):
    return retry_public_bank_payment(db, booking_id, data.bank_return_url)


@router.post("/confirm-payment")
def confirm_public_booking_payment(data: PublicPaymentConfirm, db: Session = Depends(get_db)):
    if data.orderId:
        return PaymentService.capture_paypal_order(db, data.orderId)
    if data.paymentIntentId:
        return PaymentService.confirm_payment_intent(db, data.paymentIntentId)
    raise HTTPException(status_code=400, detail="paymentIntentId or orderId is required")


class PublicDiscountValidate(BaseModel):
    code: str
    tripSlug: str


class PublicDiscountResult(BaseModel):
    valid: bool
    type: str | None = None
    value: float | None = None
    message: str | None = None


@router.post("/validate-discount", response_model=PublicDiscountResult)
def validate_public_discount(data: PublicDiscountValidate, db: Session = Depends(get_db)):
    """No-auth discount check for the booking page's 'Apply' button -- guest
    checkouts never have a session token, so this can't require login like the
    admin-facing /payments/discounts/validate does."""
    trip = db.query(models.Trip).filter(models.Trip.slug == data.tripSlug).first()
    if not trip:
        return PublicDiscountResult(valid=False, message="Trip not found")
    discount = crud_module.DiscountCRUD.get_applicable(db, data.code, trip.id)
    if not discount:
        return PublicDiscountResult(valid=False, message="Invalid discount code")
    tour_departure = None
    if trip.tours:
        future = [t for t in trip.tours if t.departure_date]
        if future:
            tour_departure = min(t.departure_date for t in future)
    error = crud_module.DiscountCRUD.check_validity(discount, tour_departure)
    if error:
        return PublicDiscountResult(valid=False, message=error)
    return PublicDiscountResult(valid=True, type=discount.type, value=discount.value)


@router.get("/{booking_id}/invoice.pdf")
def download_public_invoice(booking_id: str, db: Session = Depends(get_db)):
    # Unauthenticated by design — the invoice-email "View invoice" link is opened by a
    # guest-checkout customer who has no portal session. booking_id is an unguessable
    # UUID, matching the trust model the rest of this public router already relies on.
    pdf_bytes = PDFService.generate_invoice_pdf(db, booking_id)
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f"inline; filename=invoice-{booking_id[:8]}.pdf"},
    )

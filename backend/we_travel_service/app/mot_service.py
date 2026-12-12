from __future__ import annotations
DEFAULT_CANCELLATION_TERMS = [
    "More than 90 days - 15% of the price",
    "65 to 90 days - 25% of the price",
    "32 to 64 days - 75% of the price",
    "15 to 31 days - 85% of the price",
    "7 to 14 days - 95% of the price",
    "Less than 7 days - 100% of the price",
    "Once air tickets are issued, they will generate 100% of the expenses, unless the rate permits changes or full or partial refunds.",
]
DEFAULT_LEAD_DAYS = 90


def default_cancellation_terms() -> list:
    """Site settings → Booking defaults as text lines (platform tests 25/11
    #2.15); the constant above only if the settings can't be read."""
    try:
        from . import site_settings as ss
        b = ss.booking_defaults()
        lines = ss.cancellation_lines(b.get("cancellationTerms") or [], b.get("cancellationNote"))
        return lines or list(DEFAULT_CANCELLATION_TERMS)
    except Exception:  # noqa: BLE001
        return list(DEFAULT_CANCELLATION_TERMS)


def default_lead_days() -> int:
    try:
        from . import site_settings as ss
        return int(ss.booking_defaults().get("leadDays", DEFAULT_LEAD_DAYS))
    except Exception:  # noqa: BLE001
        return DEFAULT_LEAD_DAYS

"""Business logic for the standalone "Make Your Own Trip" (MOT) product.

Pricing is server-authoritative and issued as a short-lived *quote token*
(`mot_price_quotes`). Checkout references the quote id, so hotel / flight /
add-on prices can never be tampered with from the client.
"""

import json
import logging
import re
import secrets
from datetime import datetime, timedelta, date, timezone
from typing import List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from . import models
from .crud import DiscountCRUD
from .schemas import mot_schemas as S
from .integrations.stripe import StripeClient

logger = logging.getLogger(__name__)

QUOTE_TTL_MINUTES = 45
# Voluntary "Save Carbon CO2" contribution bounds (trip currency). Mirrored in the
# wizard's src/lib/co2Offset.ts — keep the two in sync.
CO2_OFFSET_MIN = 1.0
CO2_OFFSET_MAX = 10000.0
_MONTHS = ["January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"]
_DEFAULT_SEASON = ["April", "May", "June", "July", "August", "September", "October"]
_DEFAULT_WEEKDAYS = ["Monday", "Wednesday", "Friday"]
_NON_PUBLIC_TRIP = {"draft", "daft", "archived", "cancelled", "deactivated"}


# ── helpers ──────────────────────────────────────────────────────────────────
def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s or f"mot-{secrets.token_hex(3)}"


def unique_slug(db: Session, base: str, exclude_id: Optional[str] = None) -> str:
    base = slugify(base)
    candidate = base
    n = 2
    while True:
        q = db.query(models.MOTTripConfig).filter(models.MOTTripConfig.slug == candidate)
        if exclude_id:
            q = q.filter(models.MOTTripConfig.id != exclude_id)
        if not q.first():
            return candidate
        candidate = f"{base}-{n}"
        n += 1


def _loads(text_val: Optional[str], default):
    if not text_val:
        return default
    try:
        v = json.loads(text_val)
        return v if v is not None else default
    except Exception:
        return default


def _lines(value) -> List[str]:
    """Normalise a stored conditions blob into a flat list of strings."""
    if not value:
        return []
    if isinstance(value, str):
        value = _loads(value, [])
    if isinstance(value, dict):
        value = value.get("lines") or value.get("policy_lines") or []
    if isinstance(value, list):
        return [str(x) for x in value if str(x).strip()]
    return []


def _enum_val(v, default: str) -> str:
    return getattr(v, "value", v) if v is not None else default


# ── serialisation ────────────────────────────────────────────────────────────
def serialize_trip(cfg: models.MOTTripConfig) -> dict:
    return {
        "id": cfg.id,
        "slug": cfg.slug,
        "title": cfg.title,
        "destination": cfg.destination,
        "country": cfg.country,
        "summary": cfg.summary,
        "hero_image": cfg.hero_image,
        "gallery": _loads(cfg.gallery_json, []),
        "currency": cfg.currency or "EUR",
        "status": _enum_val(cfg.status, "DRAFT"),
        "min_days": cfg.min_days or 1,
        "starting_price": cfg.starting_price or 0.0,
        "season_months": _loads(cfg.season_months_json, []),
        "start_weekdays": _loads(cfg.start_weekdays_json, []),
        "booking_lead_days": cfg.booking_lead_days or 0,
        "min_pax": cfg.min_pax or 1,
        "max_pax": cfg.max_pax or 20,
        "activity_level": _enum_val(cfg.activity_level, "MEDIUM"),
        "city_nights": _loads(cfg.city_nights_json, []),
        "deposit_per_person": cfg.deposit_per_person or 0.0,
        "pre_night_price_per_person": cfg.pre_night_price_per_person or 0.0,
        "booking_conditions": _lines(cfg.booking_conditions_json),
        "cancellation_terms": _lines(cfg.cancellation_terms_json) or default_cancellation_terms(),
        "included": _lines(getattr(cfg, "included_json", None)),
        "not_included": _lines(getattr(cfg, "not_included_json", None)),
        "transportation": getattr(cfg, "transportation", "") or "",
        "payment_schedule_template": _loads(cfg.payment_schedule_template_json, []),
        "packages": _packages(cfg),
        "duration_flex_days": int(getattr(cfg, "duration_flex_days", 0) or 0),
        "extra_night_land_price_per_person": float(getattr(cfg, "extra_night_land_price_per_person", 0.0) or 0.0),
        "flight_service_fee": float(getattr(cfg, "flight_service_fee", 80.0) or 0.0),
        "flight_card_fee_percent": float(getattr(cfg, "flight_card_fee_percent", 2.5) or 0.0),
        "hotels": _hotels(cfg),
        "is_mot_enabled": bool(cfg.is_mot_enabled),
        "addons": [_addon(a) for a in sorted(cfg.addons, key=lambda x: x.sort_order or 0) if a.is_active],
        "itinerary": [_day(d) for d in sorted(cfg.itinerary, key=lambda x: x.day_number or 0)],
        "highlights": [_hl(h) for h in sorted(cfg.highlights, key=lambda x: x.sort_order or 0)],
        "created_at": cfg.created_at,
        "updated_at": cfg.updated_at,
    }


def _addon(a: models.MOTTripAddon) -> dict:
    return {
        "id": a.id, "config_id": a.config_id, "title": a.title, "description": a.description,
        "image_url": a.image_url, "price": a.price or 0.0, "currency": a.currency or "EUR",
        "pricing_type": _enum_val(a.pricing_type, "PER_PERSON"),
        "category": _enum_val(a.category, "OTHER"),
        "is_default": bool(a.is_default), "max_quantity": a.max_quantity or 10,
        "sort_order": a.sort_order or 0, "is_active": bool(a.is_active), "created_at": a.created_at,
    }


def _day(d: models.MOTItineraryDay) -> dict:
    return {"id": d.id, "day_number": d.day_number, "title": d.title, "body": d.body, "image_url": d.image_url}


def _hl(h: models.MOTHighlight) -> dict:
    return {"id": h.id, "sort_order": h.sort_order or 0, "title": h.title,
            "description": h.description, "image_url": h.image_url}


def _packages(cfg: models.MOTTripConfig) -> List[dict]:
    """Normalise the stored packages blob into a stable list of dicts, giving
    every row an id so the wizard can reference it in a quote request."""
    raw = _loads(getattr(cfg, "packages_json", None), [])
    if isinstance(raw, dict):
        raw = raw.get("items") or raw.get("packages") or []
    out: List[dict] = []
    for i, p in enumerate(raw if isinstance(raw, list) else []):
        if not isinstance(p, dict):
            continue
        name = str(p.get("name") or p.get("title") or f"Package {i + 1}").strip()
        if not name:
            continue
        out.append({
            "id": str(p.get("id") or f"pkg{i}"),
            "name": name,
            "price": round(float(p.get("price") or 0.0), 2),
            "description": p.get("description") or None,
            "deposit_amount": (round(float(p["deposit_amount"]), 2)
                               if p.get("deposit_amount") not in (None, "") else None),
            "currency": p.get("currency") or cfg.currency or "EUR",
            "min_pax": int(p["min_pax"]) if p.get("min_pax") else None,
            "max_pax": int(p["max_pax"]) if p.get("max_pax") else None,
        })
    return out


# Admin-set bed configuration of a curated hotel room -> guests it sleeps.
BED_CAPACITY = {"SINGLE": 1, "DOUBLE": 2, "TWIN": 2, "TRIPLE": 3}


def _hotels(cfg: models.MOTTripConfig) -> List[dict]:
    """Normalise the admin-curated hotels blob, giving every row a stable id
    so the wizard's hotel-search response can reference it as a hotel_id."""
    raw = _loads(getattr(cfg, "hotels_json", None), [])
    if isinstance(raw, dict):
        raw = raw.get("items") or raw.get("hotels") or []
    out: List[dict] = []
    for i, h in enumerate(raw if isinstance(raw, list) else []):
        if not isinstance(h, dict):
            continue
        city = str(h.get("city") or "").strip()
        name = str(h.get("name") or "").strip()
        if not city or not name:
            continue
        out.append({
            "id": str(h.get("id") or f"hotel{i}"),
            "city": city,
            "name": name,
            "location": h.get("location") or None,
            "price_per_night": round(float(h.get("price_per_night") or 0.0), 2),
            "currency": h.get("currency") or cfg.currency or "EUR",
            "rating": round(float(h.get("rating") or 4.5), 1),
            "image_url": h.get("image_url") or None,
            "bed_type": h.get("bed_type") if h.get("bed_type") in BED_CAPACITY else None,
        })
    return out


def hotels_for_city(cfg: models.MOTTripConfig, city: str) -> List[dict]:
    target = (city or "").strip().lower()
    return [h for h in _hotels(cfg) if h["city"].strip().lower() == target]


def resolve_package(cfg: models.MOTTripConfig, package_id: Optional[str]) -> Optional[dict]:
    if not package_id:
        return None
    for p in _packages(cfg):
        if p["id"] == package_id or p["name"] == package_id:
            return p
    return None


def list_item(cfg: models.MOTTripConfig) -> dict:
    return {
        "id": cfg.id, "slug": cfg.slug, "title": cfg.title, "destination": cfg.destination,
        "status": _enum_val(cfg.status, "DRAFT"), "currency": cfg.currency or "EUR",
        "starting_price": cfg.starting_price or 0.0, "min_days": cfg.min_days or 1,
        "hero_image": cfg.hero_image, "gallery": _loads(cfg.gallery_json, []),
        "is_mot_enabled": bool(cfg.is_mot_enabled), "updated_at": cfg.updated_at,
    }


# ── derive a MOT trip from a regular `trips` row ──────────────────────────────
# So the MOT catalogue is never empty: any published tour that has a price and a
# scheduled/placeholder date is offered as a "make your own" starting point. The
# first time such a trip is opened / quoted it is materialised as a real
# `mot_trip_configs` row (below) so bookings and the admin have something concrete
# to work with; an operator can then curate or unpublish it.
def _regex_days(text) -> Optional[int]:
    import re
    if not text:
        return None
    m = re.search(r"\d+", str(text))
    return int(m.group()) if m else None


def _grouped_city_nights(trip) -> list:
    seq = [i.overnight_city for i in sorted(trip.itineraries, key=lambda x: (x.day_number or 0))
           if getattr(i, "overnight_city", None)]
    out: list = []
    for c in seq:
        if out and out[-1]["city"].lower() == str(c).lower():
            out[-1]["nights"] += 1
        else:
            out.append({"city": str(c), "country": None, "nights": 1})
    return out


def _departure_calendar(trip) -> tuple[list, list]:
    months, weekdays = [], []
    for t in (getattr(trip, "tours", None) or []):
        d = getattr(t, "departure_date", None)
        if not d:
            continue
        mn, wd = d.strftime("%B"), d.strftime("%A")
        if mn not in months:
            months.append(mn)
        if wd not in weekdays:
            weekdays.append(wd)
    return months, weekdays


def _trip_is_eligible(trip) -> bool:
    raw = getattr(trip.status, "value", str(trip.status or "")).strip().lower()
    if raw in _NON_PUBLIC_TRIP:
        return False
    has_price = any(p.price for p in (trip.packages or []))
    has_dates = bool(trip.start_date) or any(getattr(t, "departure_date", None) for t in (trip.tours or []))
    return has_price and has_dates


def derive_config_from_trip(db: Session, trip) -> models.MOTTripConfig:
    """Build an *unsaved* MOTTripConfig from a regular trip (read-only view)."""
    from . import crud as trip_crud
    meta = trip_crud._parse_trip_metadata(trip)
    pkgs = trip_crud._wizard_packages_detailed_or_fallback(trip, meta) or []
    prices = [p["price"] for p in pkgs if p.get("price")]
    deposits = [p["depositAmount"] for p in pkgs if p.get("depositAmount")]
    starting_price = round(min(prices), 2) if prices else 0.0
    deposit = round(min(deposits), 2) if deposits else round(starting_price * 0.2, 2)
    # Carry the trip's real packages across so the MOT wizard can offer a
    # package-level choice (its price becomes the per-person land base).
    derived_packages = [
        {
            "id": str(p.get("id") or f"pkg{idx}"),
            "name": p.get("name") or p.get("title") or f"Package {idx + 1}",
            "price": round(float(p.get("price") or 0.0), 2),
            "description": p.get("description") or None,
            "deposit_amount": (round(float(p["depositAmount"]), 2)
                               if p.get("depositAmount") else None),
            "currency": p.get("currency") or "EUR",
            "min_pax": p.get("min_pax") or p.get("minPax"),
            "max_pax": p.get("max_pax") or p.get("maxPax"),
        }
        for idx, p in enumerate(pkgs) if (p.get("name") or p.get("title"))
    ]
    months, weekdays = _departure_calendar(trip)
    min_days = (trip.duration_days or _regex_days(trip.duration)
                or (len(trip.itineraries) or None) or 3)
    city_nights = _grouped_city_nights(trip) or (
        [{"city": trip.destination, "country": None, "nights": min_days}] if trip.destination else []
    )

    cfg = models.MOTTripConfig(
        id=f"derived:{trip.id}",
        trip_id=trip.id,
        slug=trip.slug or trip.id,
        title=trip.title or trip.destination or "Custom trip",
        destination=trip.destination,
        country=None,
        summary=(trip.description or "")[:600] or None,
        hero_image=trip.cover_image,
        gallery_json=json.dumps([trip.cover_image] if trip.cover_image else []),
        currency="EUR",
        status=models.MOTTripStatus.PUBLISHED,
        min_days=int(min_days),
        starting_price=starting_price,
        season_months_json=json.dumps(months or _DEFAULT_SEASON),
        start_weekdays_json=json.dumps(weekdays or _DEFAULT_WEEKDAYS),
        booking_lead_days=trip_crud.trip_booking_policy(meta).get("bookingLeadDays") or default_lead_days(),
        min_pax=trip.min_pax or 1,
        max_pax=trip.max_pax or 20,
        activity_level=models.ActivityLevel.MEDIUM,
        city_nights_json=json.dumps(city_nights),
        deposit_per_person=deposit,
        pre_night_price_per_person=0.0,
        booking_conditions_json=json.dumps({"lines": trip_crud._metadata_string_list(meta.get("bookingConditions"))}),
        cancellation_terms_json=json.dumps({"policy_lines": trip_crud._metadata_string_list(meta.get("cancellation")) or default_cancellation_terms()}),
        included_json=json.dumps(trip_crud._metadata_string_list(meta.get("includedItems")) or (trip_crud._split_lines(trip.includes) if hasattr(trip, "includes") else [])),
        not_included_json=json.dumps(trip_crud._metadata_string_list(meta.get("notIncludedItems")) or (trip_crud._split_lines(trip.excludes) if hasattr(trip, "excludes") else [])),
        transportation=meta.get("transportation") or (meta.get("transport") and meta.get("transport")[0].get("mode") if isinstance(meta.get("transport"), list) and meta.get("transport") and isinstance(meta.get("transport")[0], dict) else None) or None,
        payment_schedule_template_json=json.dumps([
            {"name": "Hotels & flights", "kind": "at_reservation", "offset_days": 0},
            {"name": "Final balance", "kind": "final", "offset_days": 30},
        ]),
        packages_json=json.dumps(derived_packages),
        duration_flex_days=0,
        extra_night_land_price_per_person=0.0,
        flight_service_fee=80.0,
        flight_card_fee_percent=2.5,
        is_mot_enabled=True,
    )
    cfg.itinerary = [
        models.MOTItineraryDay(
            id=f"d{idx}", config_id=cfg.id, day_number=i.day_number or (idx + 1),
            title=i.title, body=i.description,
            image_url=(_loads(i.images, []) or [None])[0],
        )
        for idx, i in enumerate(sorted(trip.itineraries, key=lambda x: (x.day_number or 0)))
    ]
    cfg.highlights = [
        models.MOTHighlight(id=f"h{idx}", config_id=cfg.id, sort_order=idx, title=line, description=None)
        for idx, line in enumerate(trip_crud._metadata_string_list(meta.get("highlights")))
    ]
    cfg.addons = [
        models.MOTTripAddon(
            id=f"a{idx}", config_id=cfg.id, title=a.get("name") or a.get("title") or "Add-on",
            description=a.get("description"), image_url=a.get("image_url"),
            price=trip_crud._to_float(a.get("price")) or 0.0, currency="EUR",
            pricing_type=models.AddonPricingType.PER_PERSON, category=models.AddonCategory.OTHER,
            is_default=False, max_quantity=10, sort_order=idx, is_active=True,
        )
        for idx, a in enumerate(trip_crud._wizard_addons_detailed(meta))
    ]
    return cfg


def _find_trip(db: Session, slug: str):
    q = db.query(models.Trip).filter(models.Trip.slug == slug).first()
    return q or db.query(models.Trip).filter(models.Trip.id == slug).first()


def get_or_materialise_config(db: Session, slug: str) -> Optional[models.MOTTripConfig]:
    """Real config if one exists for this slug (explicit MOT product)."""
    return db.query(models.MOTTripConfig).filter(
        models.MOTTripConfig.slug == slug,
        models.MOTTripConfig.trip_id == None,  # noqa: E711
    ).first()


def list_public_trips(db: Session) -> list:
    """Published MOT trips created in the MOT admin portal."""
    real = db.query(models.MOTTripConfig).filter(
        models.MOTTripConfig.status == models.MOTTripStatus.PUBLISHED,
        models.MOTTripConfig.is_mot_enabled == True,  # noqa: E712
        models.MOTTripConfig.trip_id == None,  # noqa: E711
    ).all()
    return [list_item(c) for c in real]


# ── available start dates ───────────────────────────────────────────────────
def available_dates(cfg: models.MOTTripConfig, year: int) -> S.MOTAvailableDatesOut:
    months = set(_loads(cfg.season_months_json, [])) or set(_MONTHS)
    weekdays = set(_loads(cfg.start_weekdays_json, [])) or {
        "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"}
    lead = cfg.booking_lead_days or 0
    earliest = date.today() + timedelta(days=lead)
    out: List[str] = []
    cur = date(year, 1, 1)
    end = date(year, 12, 31)
    while cur <= end:
        if (cur >= earliest and cur.strftime("%B") in months
                and cur.strftime("%A") in weekdays):
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return S.MOTAvailableDatesOut(
        slug=cfg.slug, year=year, allowed_months=sorted(months, key=_MONTHS.index),
        allowed_weekdays=list(weekdays), min_lead_days=lead, available_dates=out,
    )


# ── pricing ────────────────────────────────────────────────────────────────
class PricingError(ValueError):
    pass


def _validate_selection(cfg: models.MOTTripConfig, req: S.MOTQuoteRequest) -> List[str]:
    warnings: List[str] = []
    months = _loads(cfg.season_months_json, [])
    weekdays = _loads(cfg.start_weekdays_json, [])
    if months and req.start_date.strftime("%B") not in months:
        raise PricingError(f"{req.start_date.isoformat()} is outside the available season months.")
    if weekdays and req.start_date.strftime("%A") not in weekdays:
        raise PricingError(f"Trips can only start on: {', '.join(weekdays)}.")
    lead = cfg.booking_lead_days or 0
    if req.start_date < date.today() + timedelta(days=lead):
        raise PricingError(f"Start date must be at least {lead} days from today.")
    lo, hi = cfg.min_pax or 1, cfg.max_pax or 99
    pkg = resolve_package(cfg, getattr(req, "selected_package_id", None))
    if getattr(req, "selected_package_id", None) and not pkg:
        warnings.append("The selected package is no longer available; base pricing was used.")
    if pkg:
        if pkg.get("min_pax"):
            lo = max(lo, int(pkg["min_pax"]))
        if pkg.get("max_pax"):
            hi = min(hi, int(pkg["max_pax"]))
    if req.num_pax < lo or req.num_pax > hi:
        raise PricingError(f"Group size must be between {lo} and {hi} travellers.")
    adjust_raw = int(getattr(req, "duration_adjust_nights", 0) or 0)
    if adjust_raw and clamp_duration_adjust(cfg, adjust_raw) != adjust_raw:
        flex = int(getattr(cfg, "duration_flex_days", 0) or 0)
        raise PricingError(
            "This trip's length is fixed." if flex <= 0
            else f"You can only extend or reduce this trip by up to {flex} night(s)."
        )
    if req.room_selection:
        beds = req.room_selection.single + 2 * (req.room_selection.double + req.room_selection.twin)
        if beds and beds < req.num_pax:
            raise PricingError("The selected rooms do not have enough beds for the group.")
        if beds and beds - req.num_pax > 1:
            warnings.append("The selected rooms have more beds than travellers.")
    co2 = getattr(req, "co2_offset_amount", None)
    if co2:
        co2_min = float(getattr(cfg, "co2_min_amount", None) if getattr(cfg, "co2_min_amount", None) is not None else CO2_OFFSET_MIN)
        co2_max = float(getattr(cfg, "co2_max_amount", None) if getattr(cfg, "co2_max_amount", None) is not None else CO2_OFFSET_MAX)
        if co2 < co2_min or co2 > co2_max:
            raise PricingError(
                f"The carbon contribution must be between {co2_min:g} and {co2_max:,.0f}."
            )
    return warnings


def clamp_duration_adjust(cfg: models.MOTTripConfig, adjust: int) -> int:
    """A customer may extend / reduce the trip by up to `duration_flex_days`
    nights (0 = the trip length is fixed)."""
    flex = int(getattr(cfg, "duration_flex_days", 0) or 0)
    if flex <= 0:
        return 0
    return max(-flex, min(flex, int(adjust or 0)))


def base_nights(cfg: models.MOTTripConfig) -> int:
    cn = _loads(cfg.city_nights_json, [])
    return sum(int(c.get("nights") or 0) for c in cn) if cn else (cfg.min_days or 1)


def total_nights(cfg: models.MOTTripConfig, wants_pre_night: bool,
                 duration_adjust_nights: int = 0) -> int:
    n = base_nights(cfg) + clamp_duration_adjust(cfg, duration_adjust_nights)
    n = max(1, n)
    return n + (1 if wants_pre_night else 0)


def _addon_selection(addon: models.MOTTripAddon, sel, num_pax: int) -> Tuple[int, Optional[int]]:
    """-> (quantity, travellers) for one selected add-on.

    A PER_PERSON add-on picked per traveller (`traveller_indexes`) counts the distinct
    valid travellers, quantity 1; `travellers` is None for everything else (the legacy
    quantity × every-traveller rule)."""
    idx = getattr(sel, "traveller_indexes", None)
    if idx is not None and _enum_val(addon.pricing_type, "PER_PERSON") == "PER_PERSON":
        return 1, len({i for i in idx if 0 <= i < num_pax})
    return min(sel.quantity, addon.max_quantity or 10), None


def _addon_line_total(addon: models.MOTTripAddon, qty: int, num_pax: int, nights: int,
                      rooms: int, travellers: Optional[int] = None) -> float:
    unit = addon.price or 0.0
    pt = _enum_val(addon.pricing_type, "PER_PERSON")
    if pt == "PER_PERSON":
        mult = num_pax if travellers is None else travellers
    elif pt == "PER_NIGHT":
        mult = nights
    elif pt == "PER_ROOM":
        mult = max(rooms, 1)
    else:  # PER_BOOKING
        mult = 1
    return round(unit * qty * mult, 2)


def _apply_discount(db: Optional[Session], cfg: models.MOTTripConfig, code: Optional[str],
                    base: float, warnings: List[str], expected_category: str = "discount",
                    label: str = "Discount code") -> Tuple[float, bool, Optional[str]]:
    if not db or not code or not str(code).strip():
        return 0.0, False, None
    clean = str(code).strip()
    disc = db.query(models.Discount).filter(func.lower(models.Discount.code) == clean.lower()).first()
    if not disc:
        msg = f"{label} '{clean}' is not valid."
        warnings.append(msg)
        return 0.0, False, msg

    disc_cat = (getattr(disc, "category", None) or "discount").strip().lower()
    if expected_category == "promotion_password":
        if disc_cat != "promotion_password":
            msg = f"'{clean}' is a discount code, not a Promotion Passport. Please enter it in the Discount Code field."
            warnings.append(msg)
            return 0.0, False, msg
    else:  # expected_category == "discount"
        if disc_cat == "promotion_password":
            msg = f"'{clean}' is an institutional Promotion Passport. Please enter it in the Promotion Passport field."
            warnings.append(msg)
            return 0.0, False, msg

    if disc.trip_id and getattr(cfg, "trip_id", None) and disc.trip_id != cfg.trip_id:
        msg = f"{label} '{clean}' is not valid for this trip."
        warnings.append(msg)
        return 0.0, False, msg

    val_err = DiscountCRUD.check_validity(disc)
    if val_err:
        msg = f"{label} '{clean}': {val_err}."
        warnings.append(msg)
        return 0.0, False, msg

    dtype = getattr(disc, "type", "percent")
    val = float(getattr(disc, "value", 0) or 0)
    amount = base * val / 100.0 if dtype == "percent" else val
    amount = round(min(amount, base), 2)
    if expected_category == "promotion_password":
        msg = f"Promotion passport verified for private / institutional access: {disc.code}"
    else:
        msg = f"Discount code verified and applied: {disc.code}"
    return amount, True, msg


def _template(cfg: models.MOTTripConfig) -> List[dict]:
    tpl = _loads(cfg.payment_schedule_template_json, [])
    if tpl:
        return tpl
    # Sensible default: deposit now, hotels+flights 100% at reservation,
    # final land balance due 30 days before departure.
    return [
        {"name": "Hotels & flights", "kind": "at_reservation", "offset_days": 0},
        {"name": "Final balance", "kind": "final", "offset_days": 30},
    ]


def build_schedule(cfg: models.MOTTripConfig, start: date, currency: str,
                   deposit: float, at_reservation_extra: float,
                   grand_total: float) -> List[dict]:
    rows: List[dict] = [{
        "name": "Deposit", "kind": "deposit", "due_date": date.today(),
        "amount": round(deposit, 2), "currency": currency,
    }]
    balance = round(grand_total - deposit, 2)
    tpl = _template(cfg)
    allocated = 0.0
    tpl_rows: List[dict] = []
    for r in tpl:
        kind = r.get("kind", "installment")
        due = date.today() if kind == "at_reservation" else (start - timedelta(days=int(r.get("offset_days") or 0)))
        if r.get("amount") is not None:
            amt = float(r["amount"])
        elif r.get("percent") is not None:
            amt = round(balance * float(r["percent"]) / 100.0, 2)
        elif kind == "at_reservation":
            amt = round(at_reservation_extra, 2)
        else:
            amt = None  # fill remainder later
        tpl_rows.append({"name": r.get("name") or kind.title(), "kind": kind,
                         "due_date": due, "amount": amt, "currency": currency})
        if amt:
            allocated += amt
    remainder = round(balance - allocated, 2)
    # give any unallocated remainder to the last row without an explicit amount,
    # else append a final balance row.
    filled = False
    for r in reversed(tpl_rows):
        if r["amount"] is None:
            r["amount"] = max(remainder, 0.0)
            filled = True
            break
    if not filled and remainder > 0.01:
        tpl_rows.append({"name": "Final balance", "kind": "final",
                         "due_date": start - timedelta(days=30),
                         "amount": remainder, "currency": currency})
    rows.extend([r for r in tpl_rows if (r["amount"] or 0) > 0.001])
    return rows


def compute_quote(db: Session, cfg: models.MOTTripConfig,
                  req: S.MOTQuoteRequest) -> Tuple[S.MOTQuoteBreakdown, List[dict], List[str]]:
    warnings = _validate_selection(cfg, req)
    currency = cfg.currency or "EUR"
    adjust = clamp_duration_adjust(cfg, int(getattr(req, "duration_adjust_nights", 0) or 0))
    nights = total_nights(cfg, req.wants_pre_night, adjust)
    rooms = 0
    if req.room_selection:
        rooms = req.room_selection.single + req.room_selection.double + req.room_selection.twin

    # Package selection: its per-person price replaces the trip's starting_price
    # as the land base.
    pkg = resolve_package(cfg, getattr(req, "selected_package_id", None))
    land_pp = float(pkg["price"]) if pkg else (cfg.starting_price or 0.0)
    land = round(land_pp * req.num_pax, 2)

    # Extend / reduce the trip: admin-set land rate per night per person × delta.
    duration_adjust = round(
        (getattr(cfg, "extra_night_land_price_per_person", 0.0) or 0.0) * req.num_pax * adjust, 2
    )

    hotels = 0.0
    for h in req.selected_hotels:
        hotels += round((h.price_per_night or 0.0) * (h.nights or 0), 2)
    hotels = round(hotels, 2)

    flights = round(req.selected_flight.total_price, 2) if req.selected_flight else 0.0

    # Flight Service Fee — a flight booked through us ("select from recommended
    # flights", a live offer): the per-traveller fee (€80) × every passenger on it.
    # The card fee is no longer flight-only: see card_fee below.
    flight_fees = 0.0
    if getattr(req, "flight_mode", None) == "recommended" and req.selected_flight and flights > 0:
        svc_fee = float(getattr(cfg, "flight_service_fee", 80.0) or 0.0)
        fp = getattr(req, "flight_pax", None)
        flying = (fp.adults + fp.youths + fp.children + fp.infants) if fp else req.num_pax
        flight_fees = round(svc_fee * max(1, flying), 2)

    pre_night = round((cfg.pre_night_price_per_person or 0.0) * req.num_pax, 2) if req.wants_pre_night else 0.0

    addons_total = 0.0
    by_id = {a.id: a for a in cfg.addons if a.is_active}
    for sel in req.selected_addons:
        a = by_id.get(sel.addon_id)
        if not a:
            warnings.append("An add-on selection was ignored (no longer available).")
            continue
        qty, travellers = _addon_selection(a, sel, req.num_pax)
        addons_total += _addon_line_total(a, qty, req.num_pax, nights, rooms, travellers)
    addons_total = round(addons_total, 2)

    # Voluntary "Save Carbon CO2" contribution: charged with the trip, but a donation is
    # not discountable (kept out of the discount base) and is settled through the normal
    # schedule (it lands in the final balance, or is paid in full under "full payment").
    co2_offset = round(float(getattr(req, "co2_offset_amount", None) or 0.0), 2)

    disc_amount, disc_valid, disc_msg = _apply_discount(
        db, cfg, req.discount_code,
        max(0.0, land + duration_adjust) + addons_total,
        warnings,
        expected_category="discount",
        label="Discount code",
    )
    promo_pw = getattr(req, "promotion_password", None)
    promo_discount = 0.0
    promo_valid = False
    promo_msg = None
    if promo_pw and promo_pw.strip():
        promo_discount, promo_valid, promo_msg = _apply_discount(
            db, cfg, promo_pw.strip(),
            max(0.0, land + duration_adjust) + addons_total - disc_amount,
            warnings,
            expected_category="promotion_password",
            label="Promotion passport",
        )

    discount = disc_amount + promo_discount

    disc_info = {
        "discount_code_valid": disc_valid if (req.discount_code and req.discount_code.strip()) else None,
        "discount_code_message": disc_msg if (req.discount_code and req.discount_code.strip()) else None,
        "promotion_password_valid": promo_valid if (promo_pw and promo_pw.strip()) else None,
        "promotion_password_message": promo_msg if (promo_pw and promo_pw.strip()) else None,
    }

    booking_total = round(max(
        0.0,
        land + duration_adjust + hotels + flights + flight_fees + pre_night + addons_total
        + co2_offset - discount,
    ), 2)
    # Card fee — every MOT booking: the card percentage (2.5%) of the total booking amount,
    # e.g. EUR 7,000 + 2.5% = EUR 7,175. Collected with the reservation payment.
    card_pct = float(getattr(cfg, "flight_card_fee_percent", 2.5) or 0.0)
    card_fee = round(booking_total * card_pct / 100.0, 2)
    grand_total = round(booking_total + card_fee, 2)
    deposit_pp = (pkg["deposit_amount"] if pkg and pkg.get("deposit_amount") is not None
                  else (cfg.deposit_per_person or 0.0))
    deposit = round(float(deposit_pp) * req.num_pax, 2)
    deposit = min(deposit, grand_total)
    today = date.today()

    if getattr(req, "payment_plan", "deposit") == "full":
        # Pay 100% now — one settled line, nothing left on the schedule.
        deposit = grand_total
        schedule = [{
            "name": "Full payment", "kind": "deposit", "due_date": today,
            "amount": grand_total, "currency": currency,
        }]
    else:
        schedule = build_schedule(
            cfg, req.start_date, currency, deposit,
            at_reservation_extra=hotels + flights + flight_fees + pre_night + card_fee,
            grand_total=grand_total,
        )
    due_now = round(sum(r["amount"] for r in schedule if r["due_date"] and r["due_date"] <= today), 2)
    pending = round(grand_total - due_now, 2)

    breakdown = S.MOTQuoteBreakdown(
        currency=currency, land=land, hotels=hotels, flights=flights, flight_fees=flight_fees,
        card_fee=card_fee, card_fee_percent=card_pct,
        addons=addons_total, pre_night=pre_night, duration_adjust=duration_adjust,
        co2_offset=co2_offset,
        discount=discount, deposit=deposit, grand_total=grand_total,
        due_now=due_now, pending_balance=pending,
    )
    return breakdown, schedule, warnings, disc_info


def create_quote(db: Session, cfg: models.MOTTripConfig,
                 req: S.MOTQuoteRequest) -> S.MOTQuoteResponse:
    breakdown, schedule, warnings, disc_info = compute_quote(db, cfg, req)
    expires = datetime.now(timezone.utc) + timedelta(minutes=QUOTE_TTL_MINUTES)
    payload = {
        "request": json.loads(req.model_dump_json()),
        "breakdown": breakdown.model_dump(),
        "schedule": [
            {**r, "due_date": r["due_date"].isoformat() if r.get("due_date") else None}
            for r in schedule
        ],
    }
    row = models.MOTPriceQuote(config_id=cfg.id, payload_json=json.dumps(payload), expires_at=expires)
    db.add(row)
    db.commit()
    db.refresh(row)
    return S.MOTQuoteResponse(
        quote_id=row.id, expires_at=expires, breakdown=breakdown,
        schedule=[S.MOTScheduleRow(**{**r, "due_date": r["due_date"] if r.get("due_date") else None})
                  for r in schedule],
        warnings=warnings,
        discount_code_valid=disc_info.get("discount_code_valid"),
        discount_code_message=disc_info.get("discount_code_message"),
        promotion_password_valid=disc_info.get("promotion_password_valid"),
        promotion_password_message=disc_info.get("promotion_password_message"),
    )


# ── checkout ───────────────────────────────────────────────────────────────
def _gen_reference() -> str:
    return "MOT-" + secrets.token_hex(3).upper()


_MOT_LANGUAGE_NAMES = {
    "en": "English", "es": "Spanish", "fr": "French", "pt": "Portuguese", "ca": "Catalan", "it": "Italian",
}


def _sync_mot_contact(db: Session, req: S.MOTCheckoutRequest) -> None:
    """cf261126 contact-data (B5): a Make-Your-Own-Trip checkout creates/updates
    the buyer's contact (CRM lead + marketing contact) with the lead
    traveller's data, merged — blanks never wipe existing values. Marketing
    consent only when the newsletter box was ticked. Best-effort: never
    raises, never affects the booking (already committed)."""
    try:
        from backend.brevo_services.app.identity import resolve_or_create_contact, save_form_data

        name_parts = (req.buyer_name or "").strip().split(None, 1)
        buyer_email = str(req.buyer_email or "").strip().lower()
        lead = next(
            (p for p in req.passengers if str(p.email or "").strip().lower() == buyer_email),
            req.passengers[0] if req.passengers else None,
        )
        subscribed = bool(getattr(req, "newsletter_subscribed", False))
        resolved = resolve_or_create_contact(
            db,
            buyer_email,
            first_name=(lead.first_name if lead else None) or (name_parts[0] if name_parts else None),
            last_name=(lead.last_name if lead else None) or (name_parts[1] if len(name_parts) > 1 else None),
            phone=(req.buyer_phone or "").strip() or None,
            source="Make Your Own Trip Booking",
            marketing_opt_in=subscribed,
            consent_source="Make Your Own Trip Booking" if subscribed else None,
        )
        lead_cols = _mot_passenger_columns(lead) if lead else {}
        save_form_data(db, resolved.contact, {
            "address": lead_cols.get("address_street"),
            "address_number": lead_cols.get("address_number"),
            "address_floor": lead_cols.get("address_floor"),
            "postal_code": lead_cols.get("postal_code"),
            "city": lead_cols.get("city"),
            "province": lead_cols.get("province"),
            "country": lead_cols.get("country"),
            "date_of_birth": lead.date_of_birth.isoformat() if lead and lead.date_of_birth else None,
            "nationality": lead_cols.get("nationality"),
            "passport_number": lead_cols.get("passport_number"),
            "vat_number": getattr(req, "billing_vat_number", None),
        }, source="Make Your Own Trip Booking", keep_unknown=False, context="Make Your Own Trip Booking")
        site_language = _MOT_LANGUAGE_NAMES.get((getattr(req, "language", None) or "").strip().lower()[:2])
        if site_language and not resolved.contact.language:
            resolved.contact.language = site_language
        db.commit()
        from backend.brevo_services.app import automation_bus, models as brevo_models
        automation_bus.emit(db, brevo_models.AutomationTriggerType.BOOKING_CREATED, resolved.contact.id)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("MOT booking contact sync failed: %s", exc)


def _mot_lead_index(req: S.MOTCheckoutRequest) -> int:
    buyer_email = str(req.buyer_email or "").strip().lower()
    return next(
        (i for i, p in enumerate(req.passengers) if str(p.email or "").strip().lower() == buyer_email),
        0,
    )


def _mot_passenger_columns(p: S.PassengerDetail) -> dict:
    """mot_booking_passengers columns for one checkout traveller."""
    from .person_fields import address_columns, clean

    address = address_columns(p)
    if not address["address_street"] and p.address:
        address["address_street"] = clean(p.address, 200)  # older one-line address
    return {
        "first_name": p.first_name.strip()[:100],
        "last_name": p.last_name.strip()[:100],
        "email": clean(p.email, 255),
        "phone": clean(p.phone, 60),
        "passport_number": clean(p.passport_number, 40),
        "date_of_birth": p.date_of_birth,
        "nationality": clean(p.nationality, 120),
        **address,
    }


def _mot_billing(req: S.MOTCheckoutRequest) -> dict:
    """Invoice details; the lead traveller's address when none was sent."""
    from .person_fields import ADDRESS_LIMITS, billing_columns, billing_with_fallback

    lead = req.passengers[_mot_lead_index(req)] if req.passengers else None
    lead_cols = _mot_passenger_columns(lead) if lead else {}
    return billing_with_fallback(
        billing_columns(req),
        {k: lead_cols.get(k) for k in ADDRESS_LIMITS},
        lead_name=req.buyer_name,
    )


def checkout(db: Session, req: S.MOTCheckoutRequest,
             user_id: Optional[str], api_base_url: Optional[str] = None) -> S.MOTCheckoutResponse:
    quote = db.query(models.MOTPriceQuote).filter(models.MOTPriceQuote.id == req.quote_id).first()
    if not quote:
        raise PricingError("This quote has expired. Please review your trip and try again.")
    if quote.expires_at and quote.expires_at < datetime.now(timezone.utc):
        raise PricingError("This quote has expired. Please review your trip and try again.")
    if req.payment_method == "openbank":
        # Fail before any booking row / seat lock exists.
        _check_bank_payment_available(json.loads(quote.payload_json)["breakdown"]["currency"], req.bank_return_url)

    payload = json.loads(quote.payload_json)
    q_req = S.MOTQuoteRequest(**payload["request"])
    b = payload["breakdown"]
    cfg = db.query(models.MOTTripConfig).filter(models.MOTTripConfig.id == quote.config_id).first()
    if not cfg:
        raise PricingError("This trip is no longer available.")

    adjust = clamp_duration_adjust(cfg, int(getattr(q_req, "duration_adjust_nights", 0) or 0))
    start_dt = datetime.combine(q_req.start_date, datetime.min.time())
    end_dt = start_dt + timedelta(days=total_nights(cfg, q_req.wants_pre_night, adjust))
    currency = b["currency"]
    sel_pkg = resolve_package(cfg, getattr(q_req, "selected_package_id", None))
    flight_mode = req.flight_mode or getattr(q_req, "flight_mode", None)

    # Re-verify flight seat availability prior to creating booking (prevent double booking).
    #
    # Every flight search mints brand-new `flight_offers` rows, so two users searching
    # the same route at the same time end up with two DIFFERENT offer_ids for the SAME
    # physical flight. A lock/check keyed on offer_id therefore never contends between
    # them. Instead we resolve the offer's stable `flight_identity_key` (carrier +
    # flight number + departure time + fare, independent of which search produced the
    # row) and take a Postgres transaction-scoped advisory lock on THAT key. Any other
    # concurrent checkout for the same real flight — regardless of which offer_id it
    # holds — blocks on the same lock until this transaction commits or rolls back, so
    # the capacity check below and the MOTBooking insert further down are effectively
    # atomic. The lock releases automatically at commit/rollback; no cleanup needed.
    if q_req.selected_flight and getattr(q_req.selected_flight, "offer_id", None):
        try:
            from .integrations.servivuelo_client import _get_booked_seats_map
            from .flights_crud import FlightOfferCRUD
            off = FlightOfferCRUD.get(db, q_req.selected_flight.offer_id)
            if off:
                identity_key = off.flight_identity_key or f"offer:{off.id}"
                FlightOfferCRUD.acquire_flight_lock(db, identity_key)
                booked_map = _get_booked_seats_map(db)
                raw_avail = off.available_seats
                if raw_avail is None:
                    logger.warning(
                        "FlightOffer %s has no persisted available_seats; skipping hard capacity re-check.",
                        off.id,
                    )
                else:
                    booked_seats = booked_map.get(identity_key, 0) or booked_map.get(str(off.id), 0)
                    remaining_seats = max(0, int(raw_avail) - int(booked_seats))
                    if q_req.num_pax > remaining_seats:
                        raise PricingError(f"The selected flight no longer has enough seats available ({remaining_seats} remaining). Please select an alternative flight.")
        except PricingError:
            raise
        except Exception as _seat_chk_err:
            logger.warning("Flight seat capacity re-check ignored: %s", _seat_chk_err)

    booking = models.MOTBooking(
        reference=_gen_reference(),
        config_id=cfg.id,
        quote_id=quote.id,
        trip_id=cfg.trip_id,
        user_id=user_id,
        customer_name=req.buyer_name,
        customer_email=req.buyer_email,
        customer_phone=req.buyer_phone,
        start_date=start_dt,
        end_date=end_dt,
        num_pax=q_req.num_pax,
        room_selection_json=json.dumps(q_req.room_selection.model_dump()) if q_req.room_selection else None,
        passenger_details_json=json.dumps([p.model_dump(mode="json") for p in req.passengers]),
        pre_night_stay_json=json.dumps({
            "wanted": True,
            "date": q_req.pre_night_date.isoformat() if q_req.pre_night_date else None,
            "cost": b["pre_night"],
        }) if q_req.wants_pre_night else None,
        selected_hotels_json=json.dumps([h.model_dump() for h in q_req.selected_hotels]),
        selected_addons_json=json.dumps([s.model_dump() for s in q_req.selected_addons]),
        selected_flights_json=json.dumps(q_req.selected_flight.model_dump()) if q_req.selected_flight else None,
        price_breakdown_json=json.dumps(b),
        land_price=b["land"], hotels_price=b["hotels"], flights_price=b["flights"],
        flight_fees_amount=b.get("flight_fees", 0.0),
        addons_price=b["addons"], pre_night_price=b["pre_night"], deposit_amount=b["deposit"],
        duration_adjust_nights=adjust, duration_adjust_amount=b.get("duration_adjust", 0.0),
        co2_offset_amount=b.get("co2_offset", 0.0),
        selected_package_json=json.dumps(sel_pkg) if sel_pkg else None,
        discount_code=q_req.discount_code or getattr(req, "discount_code", None),
        promotion_password=getattr(q_req, "promotion_password", None) or getattr(req, "promotion_password", None),
        discount_amount=b["discount"],
        grand_total=b["grand_total"], due_now=b["due_now"], pending_balance=b["pending_balance"],
        currency=currency,
        flight_needed=bool(q_req.flight_needed) or flight_mode in ("recommended", "arrange"),
        flight_mode=flight_mode,
        flight_notes=req.flight_notes,
        payment_plan=getattr(q_req, "payment_plan", "deposit"),
        source_language=getattr(req, "language", None) or "en",
        status=models.MOTBookingStatus.RESERVED,
        payment_status="pending",
        approval_status="pending",
        # Form fields 01/12
        payment_method=req.payment_method,
        terms_accepted_at=datetime.now(timezone.utc) if req.terms_accepted else None,
        privacy_consent_at=datetime.now(timezone.utc) if req.privacy_consent else None,
        newsletter_opt_in=req.newsletter_subscribed,
        **_mot_billing(req),
    )
    db.add(booking)
    db.flush()

    # One row per traveller, one column per checkout field (form fields 01/12).
    lead_index = _mot_lead_index(req)
    for i, p in enumerate(req.passengers):
        db.add(models.MOTBookingPassenger(
            mot_booking_id=booking.id, sort_order=i, is_lead=(i == lead_index),
            **_mot_passenger_columns(p),
        ))

    # add-on line items
    by_id = {a.id: a for a in cfg.addons}
    nights = total_nights(cfg, q_req.wants_pre_night, adjust)
    rooms = 0
    if q_req.room_selection:
        rooms = q_req.room_selection.single + q_req.room_selection.double + q_req.room_selection.twin
    for sel in q_req.selected_addons:
        a = by_id.get(sel.addon_id)
        if not a:
            continue
        qty, travellers = _addon_selection(a, sel, q_req.num_pax)
        if travellers == 0:
            continue
        db.add(models.MOTBookingAddon(
            mot_booking_id=booking.id, addon_id=a.id, title=a.title,
            unit_price=a.price or 0.0, pricing_type=_enum_val(a.pricing_type, "PER_PERSON"),
            # per-traveller add-ons record how many travellers took it (who: selected_addons_json)
            quantity=travellers if travellers is not None else qty,
            line_total=_addon_line_total(a, qty, q_req.num_pax, nights, rooms, travellers),
        ))

    # payment schedule
    for i, r in enumerate(payload["schedule"]):
        due = date.fromisoformat(r["due_date"]) if r.get("due_date") else None
        kind = r.get("kind", "installment")
        status = models.MOTScheduleStatus.DUE if (due and due <= date.today()) else models.MOTScheduleStatus.PENDING
        db.add(models.MOTPaymentSchedule(
            mot_booking_id=booking.id, sort_order=i, name=r.get("name"), kind=kind,
            due_date=due, amount=round(float(r.get("amount") or 0.0), 2), currency=currency,
            status=status,
        ))

    # PayPal one-time payment for the amount due now. MOT no longer offers
    # auto-charge of remaining installments (that required Stripe's saved-card
    # off-session charging, which has no simple PayPal equivalent — PayPal
    # Reference Transactions/Vault needs separate merchant approval). Any
    # remaining balance on a deposit plan is collected manually later.
    paypal_order_id = None
    if req.payment_method == "paypal" and booking.due_now > 0:
        try:
            from .integrations.paypal import PayPalClient
            result = PayPalClient.create_order(amount=booking.due_now, currency=currency)
            paypal_order_id = result["order_id"]
            # Reusing this column as a generic "payment provider reference" —
            # it held the Stripe payment_intent_id before PayPal replaced Stripe.
            booking.stripe_payment_intent_id = paypal_order_id
        except Exception as exc:  # noqa: BLE001
            logger.error("MOT PayPal order creation failed for %s: %s", booking.id, exc)
            db.rollback()
            raise PricingError("We could not start the payment. Please try again.")

    # Global Payments Open Banking: start the bank payment now; the booking sits
    # at payment_status="pending_payment" until GP confirms it server-side
    # (webhook or confirm_bank_payment). No confirmation email until then.
    bank_txn = None
    if req.payment_method == "openbank" and booking.due_now > 0:
        try:
            bank_txn = _start_bank_payment(booking, req.bank_return_url, api_base_url)
        except PricingError:
            db.rollback()
            raise

    db.commit()
    db.refresh(booking)

    _sync_mot_contact(db, req)  # cf261126 contact-data
    db.refresh(booking)

    _maybe_create_flight_booking(db, q_req, req, booking)

    # For zero-due or non-immediate payments (e.g. bank transfer), send confirmation emails right away
    if booking.due_now <= 0 or req.payment_method == "bank":
        send_mot_booking_emails(db, booking)

    return S.MOTCheckoutResponse(
        id=booking.id, reference=booking.reference, status=_enum_val(booking.status, "RESERVED"),
        payment_status=booking.payment_status, currency=currency,
        grand_total=booking.grand_total, due_now=booking.due_now,
        pending_balance=booking.pending_balance,
        paypal_order_id=paypal_order_id,
        bank_transaction_id=bank_txn["transaction_id"] if bank_txn else None,
        bank_redirect_url=bank_txn["redirect_url"] if bank_txn else None,
        bank_return_reachable=bank_txn["return_reachable"] if bank_txn else None,
        schedule=[_schedule_out(s) for s in booking.schedule],
    )


def create_paypal_order_for_booking(db: Session, booking_id: str) -> str:
    """Issues a fresh PayPal order for a booking that already exists (e.g. the
    buyer's funding source was declined and PayPal's SDK restarted the button).
    Reuses the existing reservation instead of `checkout()` creating a whole new
    MOTBooking row per retry, which was piling up duplicate pending bookings."""
    booking = db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id).first()
    if not booking:
        raise PricingError("Booking not found.")
    if booking.payment_status in ("paid", "deposit_paid"):
        raise PricingError("This booking has already been paid.")
    if not booking.due_now or booking.due_now <= 0:
        raise PricingError("Nothing is due for this booking.")

    from .integrations.paypal import PayPalClient
    try:
        result = PayPalClient.create_order(amount=booking.due_now, currency=booking.currency or "EUR")
    except Exception as exc:  # noqa: BLE001
        logger.error("MOT PayPal retry order creation failed (%s): %s", booking_id, exc)
        raise PricingError("We could not start the payment. Please try again.")

    booking.stripe_payment_intent_id = result["order_id"]
    db.commit()
    return result["order_id"]


def send_mot_booking_emails(db: Session, booking: models.MOTBooking) -> None:
    """Sends separate Flight Ticket (if flights booked) and Trip Voucher emails to customer."""
    if not booking or not booking.customer_email:
        return
    try:
        from .services import EmailService
        from .email_templates import flight_ticket_email, trip_ticket_email
        from .config import settings

        cfg = booking.config or (db.query(models.MOTTripConfig).filter(models.MOTTripConfig.id == booking.config_id).first() if booking.config_id else None)
        trip_title = (cfg.title if cfg else None) or "Your Custom Architectural Journey"
        destination = (cfg.destination if cfg else None) or "Artchitectours Destination"
        # QA 12/12 #1: the booking's own itinerary page (private signed link),
        # not the trip configurator; None when TRIPS_SITE_URL is not configured.
        from . import public_urls
        trip_url = public_urls.itinerary_url("mot", booking.id)

        passengers_data = _loads(booking.passenger_details_json, [])
        selected_hotels = _loads(booking.selected_hotels_json, [])
        selected_addons = _loads(booking.selected_addons_json, [])
        flights_data = _loads(booking.selected_flights_json, None)
        schedule_data = [_schedule_out(s).model_dump() for s in booking.schedule] if booking.schedule else []

        # 0. Send Multilingual Booking Confirmation & Payment Receipt Emails
        try:
            EmailService.send_booking_confirmation(db, booking.id, booking_type="mot")
        except Exception as exc:
            logger.warning("Failed to send MOT booking confirmation email (%s): %s", booking.id, exc)

        if (booking.paid_amount or 0.0) > 0 or booking.payment_status in ("paid", "deposit_paid"):
            try:
                EmailService.send_payment_receipt(
                    db,
                    booking_type="mot",
                    booking_id=booking.id,
                    amount_paid=booking.paid_amount,
                    payment_method=booking.payment_provider or "card",
                    transaction_id=booking.stripe_payment_intent_id,
                )
            except Exception as exc:
                logger.warning("Failed to send MOT payment receipt email (%s): %s", booking.id, exc)

        # 1. Send Trip Ticket / Voucher Email
        trip_subj, trip_html = trip_ticket_email(
            customer_name=booking.customer_name or "Traveler",
            booking_reference=booking.reference or booking.id[:8].upper(),
            trip_title=trip_title,
            destination=destination,
            start_date=booking.start_date,
            end_date=booking.end_date,
            duration_days=cfg.min_days if cfg else None,
            num_pax=booking.num_pax or len(passengers_data) or 1,
            selected_hotels=selected_hotels,
            selected_addons=selected_addons,
            itinerary_highlights=[],
            grand_total=booking.grand_total or 0.0,
            paid_amount=booking.paid_amount or 0.0,
            pending_balance=booking.pending_balance or 0.0,
            currency=booking.currency or "EUR",
            payment_schedule=schedule_data,
            trip_url=trip_url,
        )
        from . import email_registry as reg
        from .email_templates import _fmt_date, _money

        lang = reg.normalize_lang(booking.source_language)
        cur = booking.currency or "EUR"
        voucher_vars = {
            "first_name": (booking.customer_name or "Traveler").split(" ")[0],
            "trip_name": trip_title,
            "destination": destination,
            "booking_ref": booking.reference or booking.id[:8].upper(),
            "start_date": _fmt_date(booking.start_date, lang=lang) if booking.start_date else "",
            "end_date": _fmt_date(booking.end_date, lang=lang) if booking.end_date else "",
            "travelers": str(booking.num_pax or len(passengers_data) or 1),
            "grand_total": _money(booking.grand_total or 0.0, cur),
            "amount_paid": _money(booking.paid_amount or 0.0, cur),
            "balance_due": _money(booking.pending_balance or 0.0, cur),
            "trip_url": trip_url or "",
            "trip_button": reg.button_html({"en": "View your trip", "es": "Ver tu viaje", "fr": "Voir votre voyage"}[lang], trip_url),
        }
        voucher_vars["booking_details"] = reg.mot_voucher_details(voucher_vars, lang)
        _send_registry_email(db, "mot_trip_voucher", booking, voucher_vars, trip_subj, trip_html)

        # 2. If Flight is booked, Send Separate Flight Ticket Email
        if flights_data:
            outbound = flights_data.get("outbound") or {}
            airline_name = flights_data.get("airline") or "Commercial Airline"
            flt_num = flights_data.get("flight_number") or outbound.get("flight_number") or "FL-101"
            orig = outbound.get("departure", {}).get("iata") or outbound.get("origin") or "Origin"
            dest = outbound.get("arrival", {}).get("iata") or outbound.get("destination") or destination
            dept_time = outbound.get("departure", {}).get("at") or str(booking.start_date or "")
            arr_time = outbound.get("arrival", {}).get("at") or str(booking.start_date or "")
            cabin = flights_data.get("cabin") or flights_data.get("cabin_class") or "Economy"
            pnr = flights_data.get("pnr") or (f"AR{booking.reference[-4:].upper()}" if booking.reference else "AR8921")

            flt_subj, flt_html = flight_ticket_email(
                customer_name=booking.customer_name or "Traveler",
                booking_reference=booking.reference or booking.id[:8].upper(),
                pnr=pnr,
                airline=airline_name,
                flight_number=flt_num,
                origin=orig,
                destination=dest,
                departure_time=dept_time,
                arrival_time=arr_time,
                cabin_class=cabin,
                passengers=passengers_data,
                baggage="1 x 23kg Checked Bag + 1 Hand Luggage (8kg)",
                total_amount=booking.flights_price or 0.0,
                # Flight Service Fee only; the card fee is charged on the whole booking, not the flight.
                flight_fee=getattr(booking, "flight_fees_amount", 0.0) or 0.0,
                card_commission=0.0,
                currency=booking.currency or "EUR",
                portal_url=trip_url,
            )
            from .email_templates import _fmt_datetime

            flight_vars = {
                "first_name": voucher_vars["first_name"],
                "booking_ref": voucher_vars["booking_ref"],
                "pnr": str(pnr).upper(),
                "airline": airline_name,
                "flight_number": flt_num,
                "origin": orig,
                "destination": dest,
                "departure_time": _fmt_datetime(dept_time) or str(dept_time or ""),
                "arrival_time": _fmt_datetime(arr_time) or str(arr_time or ""),
                "cabin_class": cabin,
                "trip_url": voucher_vars["trip_url"],
                "trip_button": voucher_vars["trip_button"],
            }
            flight_vars["flight_details"] = reg.mot_flight_details(flight_vars, lang)
            _send_registry_email(db, "mot_flight_ticket", booking, flight_vars, flt_subj, flt_html)

    except Exception as exc:
        logger.warning("Failed to send MOT booking confirmation emails (%s): %s", getattr(booking, "id", None), exc)


def _send_registry_email(db: Session, key: str, booking: models.MOTBooking, variables: dict,
                         subject: str, body: str) -> None:
    """Admin → Email templates (audit 30/11 B2): sends the admin's version of
    ``key`` in the booking's language if they customised it, otherwise the
    default / built-in ``subject`` + ``body``; nothing when switched off."""
    from .services import EmailService

    out = EmailService._custom(db, key, booking.source_language or "en", variables, subject, body)
    if out:
        EmailService._send(to=booking.customer_email, subject=out[0], body=out[1])


def _schedule_out(s: models.MOTPaymentSchedule) -> S.MOTScheduleOut:
    return S.MOTScheduleOut(
        id=s.id, sort_order=s.sort_order or 0, name=s.name, kind=s.kind,
        due_date=s.due_date, amount=s.amount or 0.0, currency=s.currency or "EUR",
        status=_enum_val(s.status, "PENDING"), paid_at=s.paid_at,
    )


def _maybe_create_flight_booking(db: Session, q_req: S.MOTQuoteRequest,
                                 req: S.MOTCheckoutRequest, booking: models.MOTBooking) -> None:
    sel = q_req.selected_flight
    offer_id = sel.offer_id if sel else None
    if not (isinstance(offer_id, str) and len(offer_id) == 36 and offer_id.count("-") == 4):
        return  # wizard fallback flight, not a live Aramix offer

    # The offer was priced for `flight_pax`. Booking it with a different head-count,
    # or booking children/infants as adults (we don't collect their birth dates),
    # would be rejected or mis-ticketed by Aramix — hand those to ops instead.
    fp = q_req.flight_pax
    if fp is not None:
        flying_adults = fp.adults + fp.youths
        reason = None
        if fp.children or fp.infants:
            reason = (f"flight priced for {flying_adults} adult(s), {fp.children} child(ren), "
                      f"{fp.infants} infant(s) — children/infants need birth dates")
        elif flying_adults != len(req.passengers):
            reason = (f"flight priced for {flying_adults} passenger(s) but "
                      f"{len(req.passengers)} traveller(s) were entered — confirm who flies")
        if reason:
            note = f"[FLIGHT BOOKING MANUAL] Offer {offer_id} not auto-booked: {reason}."
            logger.info("MOT booking %s: %s", booking.id, note)
            try:
                booking.admin_note = f"{booking.admin_note}\n{note}" if booking.admin_note else note
                db.commit()
            except Exception:
                db.rollback()
            return
    try:
        from .config import settings
        if not settings.ARAMIX_ENABLED:
            return
        from .flights_service import FlightBookingService
        from .schemas import FlightBookingCreateRequest, FlightTravelerIn
        fb_req = FlightBookingCreateRequest(
            offer_id=offer_id,
            mot_booking_id=booking.id,
            travelers=[
                FlightTravelerIn(
                    traveler_id=i + 1, type="ADT",
                    first_name=p.first_name, last_name=p.last_name,
                    email=p.email, phone=p.phone, document_number=p.passport_number,
                )
                for i, p in enumerate(req.passengers)
            ],
        )
        from .integrations.aramix.faults import AramixError, AramixUnavailable
        fb = FlightBookingService.create(db, fb_req)
        if fb and fb.booking_reference:
            logger.info("MOT flight seat reservation held with GDS: PNR=%s for MOT booking %s", fb.booking_reference, booking.id)
    except AramixUnavailable as exc:
        # Transport/config failure — Aramix never actually said "no seats". Safe to
        # defer to ops as before; the trip reservation stands.
        logger.warning("GDS unreachable while holding flight seat for MOT booking %s: %s", booking.id, exc.message)
    except AramixError as exc:
        # Aramix explicitly REJECTED the booking (e.g. the seat is genuinely gone —
        # another booking landed first at the GDS). This is the real seat-inventory
        # authority saying no. The MOT trip reservation is already committed/paid by
        # this point, so it can't be silently swallowed like a transient error: flag
        # it for ops so a human follows up for reselection/refund instead of the
        # customer believing a seat that doesn't exist is confirmed.
        logger.error("GDS REJECTED flight seat for MOT booking %s (%s): %s", booking.id, exc.code, exc.message)
        try:
            note = f"[FLIGHT BOOKING FAILED] Aramix rejected the seat ({exc.code}: {exc.message}). Needs manual reselection or refund."
            booking.admin_note = f"{booking.admin_note}\n{note}" if booking.admin_note else note
            db.commit()
        except Exception:
            db.rollback()
    except Exception as exc:  # noqa: BLE001 — never fail the trip reservation
        logger.warning("MOT flight booking deferred to ops (%s): %s", booking.id, exc)


# ── confirm payment ────────────────────────────────────────────────────────
def _confirm_resp(booking: models.MOTBooking) -> S.MOTConfirmPaymentResponse:
    return S.MOTConfirmPaymentResponse(
        id=booking.id, reference=booking.reference,
        status=_enum_val(booking.status, "RESERVED"),
        payment_status=booking.payment_status, currency=booking.currency or "EUR",
        grand_total=booking.grand_total or 0.0, due_now=booking.due_now or 0.0,
        paid_amount=booking.paid_amount or 0.0,
        pending_balance=booking.pending_balance or 0.0,
        schedule=[_schedule_out(s) for s in booking.schedule],
    )


def _mark_due_schedule_paid(db: Session, booking: models.MOTBooking, provider_ref: str) -> S.MOTConfirmPaymentResponse:
    """Marks the deposit/at-reservation/overdue schedule rows paid and rolls the
    booking totals + status forward. Shared by the Stripe and PayPal confirm paths."""
    paid_now = 0.0
    today = date.today()
    for s in booking.schedule:
        if s.status in (models.MOTScheduleStatus.PAID,):
            continue
        if s.kind in ("deposit", "at_reservation") or (s.due_date and s.due_date <= today):
            s.status = models.MOTScheduleStatus.PAID
            s.paid_at = datetime.now(timezone.utc)
            s.stripe_payment_intent_id = provider_ref
            paid_now += s.amount or 0.0

    booking.paid_amount = round((booking.paid_amount or 0.0) + paid_now, 2)
    booking.pending_balance = round(max(0.0, (booking.grand_total or 0.0) - booking.paid_amount), 2)
    if booking.pending_balance <= 0.01:
        booking.status = models.MOTBookingStatus.FULLY_PAID
        booking.payment_status = "paid"
    else:
        booking.status = models.MOTBookingStatus.PAID_DEPOSIT
        booking.payment_status = "deposit_paid"
    db.commit()
    db.refresh(booking)

    # Trigger transactional ticket emails upon payment confirmation
    send_mot_booking_emails(db, booking)

    return _confirm_resp(booking)


def confirm_payment(db: Session, booking_id: str, payment_intent_id: str) -> S.MOTConfirmPaymentResponse:
    """Legacy Stripe confirm path — kept only for bookings started before the
    PayPal switch. New checkouts use confirm_paypal_payment below."""
    booking = db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id).first()
    if not booking:
        raise PricingError("Booking not found.")
    if booking.stripe_payment_intent_id and booking.stripe_payment_intent_id != payment_intent_id:
        raise PricingError("Payment reference mismatch.")

    succeeded = False
    try:
        stripe = StripeClient._get_stripe()
        intent = stripe.PaymentIntent.retrieve(payment_intent_id)
        succeeded = getattr(intent, "status", None) == "succeeded"
    except Exception as exc:  # noqa: BLE001
        logger.error("MOT confirm_payment retrieve failed (%s): %s", booking_id, exc)
        raise PricingError("Could not verify the payment. Please contact support.")

    if not succeeded:
        return _confirm_resp(booking)
    return _mark_due_schedule_paid(db, booking, payment_intent_id)


def confirm_paypal_payment(db: Session, order_id: str, booking_id: Optional[str] = None) -> S.MOTConfirmPaymentResponse:
    if booking_id:
        booking = db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id).first()
    else:
        booking = None
    if not booking:
        # Falls back to the order id alone — this is the normal path: the
        # frontend's PayPalButtons onApprove callback only ever gets
        # data.orderID from the SDK, not the booking id, so it shouldn't
        # need to keep the original booking around in memory to confirm.
        booking = db.query(models.MOTBooking).filter(models.MOTBooking.stripe_payment_intent_id == order_id).first()
    if not booking:
        raise PricingError("Booking not found.")

    # Idempotent short-circuit: a duplicate onApprove (double click, the PayPal
    # SDK re-firing the callback, or a PayPalButtons remount) can call this
    # twice for the same order. If we've already recorded it as paid, return
    # the current state instead of hitting PayPal's capture endpoint again —
    # avoids turning an already-successful payment into a visible error.
    if booking.payment_status in ("paid", "deposit_paid"):
        return _confirm_resp(booking)

    try:
        from .integrations.paypal import PayPalClient, PayPalInstrumentDeclinedError
        result = PayPalClient.capture_order(order_id)
    except PayPalInstrumentDeclinedError:
        # PayPal declined this specific funding source (card/balance/bank) —
        # not a config bug. Prefixed so the frontend can detect it and send
        # the buyer back into PayPal to pick a different payment method,
        # instead of showing a hard "contact support" failure.
        raise PricingError("INSTRUMENT_DECLINED: Your payment method was declined. Please try a different card or payment method.")
    except Exception as exc:  # noqa: BLE001
        logger.error("MOT PayPal capture failed (%s): %s", booking_id, exc)
        raise PricingError("Could not verify the payment. Please contact support.")

    if result.get("status") != "COMPLETED":
        return _confirm_resp(booking)

    provider_ref = result.get("capture_id") or order_id
    # Deliberately NOT overwriting booking.stripe_payment_intent_id here — it
    # still holds the PayPal order_id, which is the only thing a duplicate
    # confirm call (see fallback lookup above) can use to find this booking
    # again. The capture reference is recorded per schedule row instead.
    return _mark_due_schedule_paid(db, booking, provider_ref)


# ── Global Payments Open Banking (Bank Transfer → pay by bank) ─────────────
BANK_PROVIDER = "globalpay_openbanking"


def _check_bank_payment_available(currency: str, return_url: Optional[str]) -> None:
    from .integrations.globalpay_openbanking import GlobalPayOpenBankingClient, SUPPORTED_CURRENCIES
    if not GlobalPayOpenBankingClient.is_configured():
        raise PricingError("Online bank payment is not available right now. Please use the bank wire details instead.")
    if (currency or "EUR").upper() not in SUPPORTED_CURRENCIES:
        raise PricingError(f"Online bank payment is only available for EUR trips. Please use the bank wire details for {currency} payments.")
    _validate_return_url(return_url)


def _validate_return_url(url: Optional[str]) -> str:
    from urllib.parse import urlparse
    p = urlparse(url or "")
    local = p.hostname in ("localhost", "127.0.0.1")
    if not p.hostname or not (p.scheme == "https" or (p.scheme == "http" and local)):
        raise PricingError("Invalid return URL for bank payment.")
    return url


def _with_query(url: str, **params: str) -> str:
    from urllib.parse import urlparse, urlencode, parse_qsl, urlunparse
    p = urlparse(url)
    q = dict(parse_qsl(p.query))
    q.update(params)
    return urlunparse(p._replace(query=urlencode(q)))


# Written by `bank_return_bridge.py --tunnel` (repo root, gitignored) so a new
# quick-tunnel URL is picked up without editing .env or restarting the backend.
_BRIDGE_URL_FILE = __import__("os").path.abspath(
    __import__("os").path.join(__import__("os").path.dirname(__file__), "..", "..", "..", ".bank_return_bridge_url"))
_bridge_health: dict = {}  # url -> (alive, checked_at)


def _dev_bridge_base() -> str:
    from .config import settings
    url = settings.BANK_PAY_DEV_RETURN_BRIDGE_URL or ""
    if not url:
        try:
            with open(_BRIDGE_URL_FILE, encoding="utf-8") as fh:
                url = fh.read().strip()
        except OSError:
            url = ""
    return url.rstrip("/")


def _bridge_alive(bridge: str) -> bool:
    """Quick-tunnel URLs die whenever cloudflared stops (the hostname stops
    resolving), so never hand GP a bridge we haven't just reached. Cached 30s."""
    import time
    import httpx
    alive, checked = _bridge_health.get(bridge, (False, 0.0))
    if time.time() - checked < 30:
        return alive
    try:
        alive = httpx.get(f"{bridge}/health", timeout=4.0).status_code == 200
    except Exception:  # noqa: BLE001 — DNS failure, timeout, TLS…
        alive = False
    if not alive:
        logger.warning("Bank return bridge %s is unreachable — falling back to new-tab bank flow", bridge)
    _bridge_health[bridge] = (alive, time.time())
    return alive


def _bridge_return_url(return_url: str) -> Optional[str]:
    """http://localhost return URL → https dev bridge URL, if a live bridge exists.
    The target sits in the path (base64url) because GP appends its own
    "?X-GP-Signature=…" to whatever return URL it is given."""
    import base64
    from urllib.parse import urlparse
    p = urlparse(return_url)
    if p.scheme != "http" or p.hostname not in ("localhost", "127.0.0.1"):
        return None
    bridge = _dev_bridge_base()
    if not bridge or not _bridge_alive(bridge):
        return None
    token = base64.urlsafe_b64encode(return_url.encode()).decode().rstrip("=")
    return f"{bridge}/r/{token}"


def _start_bank_payment(booking: models.MOTBooking, return_url: Optional[str],
                        api_base_url: Optional[str]) -> dict:
    """Creates the GP Open Banking SALE for booking.due_now and records it on the
    booking. Caller commits (or rolls back on PricingError)."""
    from .config import settings
    from .integrations.globalpay_openbanking import (
        GlobalPayOpenBankingClient, BankPaymentRejectedError,
    )
    return_url = _with_query(_validate_return_url(return_url), bank_booking=booking.id)
    bridged = _bridge_return_url(return_url)
    return_url = bridged or return_url
    base = (settings.BANK_PAY_WEBHOOK_BASE_URL or api_base_url or "").rstrip("/")
    status_url = f"{base}/api/v1/mot/public/bank-payment/webhook"
    try:
        txn = GlobalPayOpenBankingClient.create_bank_payment(
            amount=booking.due_now, currency=booking.currency or "EUR",
            reference=f"{booking.reference or 'MOT'}-{secrets.token_hex(4)}",
            remittance=(booking.reference or booking.id[:8]).replace("-", " "),
            payer_name=booking.customer_name or "",
            return_url=return_url, status_url=status_url,
        )
    except BankPaymentRejectedError as exc:
        logger.error("MOT bank payment rejected for %s: %s", booking.id, exc)
        raise PricingError("Your bank payment could not be started. Please use the bank wire details instead.")
    except Exception as exc:  # noqa: BLE001
        logger.error("MOT bank payment creation failed for %s: %s", booking.id, exc)
        raise PricingError("We could not start the bank payment. Please try again.")
    # Generic "payment provider reference" column (see the PayPal path above).
    booking.stripe_payment_intent_id = txn["transaction_id"]
    booking.payment_provider = BANK_PROVIDER
    booking.payment_status = "pending_payment"
    # True when the bank's "Return to merchant" can reach the site (always on
    # https; on http://localhost only via the dev bridge) → frontend redirects
    # in the same tab instead of opening the bank in a new one.
    txn["return_reachable"] = bool(bridged) or return_url.startswith("https://")
    return txn


def retry_bank_payment(db: Session, booking_id: str, return_url: str,
                       api_base_url: Optional[str]) -> S.MOTBankPaymentRetryResponse:
    """New GP bank payment for an existing unpaid booking (customer cancelled at
    their bank, or the first attempt failed) — never a second booking."""
    booking = (db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id)
               .with_for_update().first())
    if not booking:
        raise PricingError("Booking not found.")
    if booking.payment_status in ("paid", "deposit_paid") or (booking.due_now or 0) <= 0:
        raise PricingError("This booking has already been paid.")
    # The previous attempt may have completed in the meantime — never start a
    # second payment on top of a successful one.
    if booking.payment_provider == BANK_PROVIDER and booking.stripe_payment_intent_id:
        resp = _sync_bank_payment(db, booking)
        if resp.payment_status in ("paid", "deposit_paid"):
            raise PricingError("This booking has already been paid.")
    _check_bank_payment_available(booking.currency or "EUR", return_url)
    txn = _start_bank_payment(booking, return_url, api_base_url)
    db.commit()
    return S.MOTBankPaymentRetryResponse(bank_transaction_id=txn["transaction_id"],
                                         bank_redirect_url=txn["redirect_url"],
                                         bank_return_reachable=txn["return_reachable"])


def _sync_bank_payment(db: Session, booking: models.MOTBooking) -> S.MOTConfirmPaymentResponse:
    """Asks GP for the transaction status and applies it. Caller holds the row
    lock. This server-to-server lookup is the only thing that marks a bank
    payment paid — never the browser redirect or the webhook body alone."""
    from .integrations.globalpay_openbanking import GlobalPayOpenBankingClient, normalize_status
    if booking.payment_status in ("paid", "deposit_paid"):
        return _confirm_resp(booking)
    txn_id = booking.stripe_payment_intent_id
    if booking.payment_provider != BANK_PROVIDER or not txn_id:
        raise PricingError("No bank payment found for this booking.")
    try:
        txn = GlobalPayOpenBankingClient.get_transaction(txn_id)
    except Exception as exc:  # noqa: BLE001
        logger.error("MOT bank payment status lookup failed (%s / %s): %s", booking.id, txn_id, exc)
        raise PricingError("Could not check the bank payment status. Please try again shortly.")

    outcome = normalize_status(txn)
    if outcome == "paid":
        # Defence in depth: the transaction must be the one we created for this
        # booking. GP blanks `amount` once a bank payment is CAPTURED (verified in
        # sandbox), so the amount is only compared when GP returns it; the
        # amount itself was set server-side when we created this transaction.
        expected = str(int(round((booking.due_now or 0) * 100)))
        got_amount = str(txn.get("amount") or "")
        mismatch = (
            txn.get("id") not in (None, txn_id)
            or (txn.get("currency") or "").upper() != (booking.currency or "EUR").upper()
            or (got_amount and got_amount != expected)
            or (booking.reference and txn.get("reference")
                and not str(txn["reference"]).startswith(booking.reference))
        )
        if mismatch:
            logger.error("MOT bank payment %s does not match booking %s: %s %s ref=%s (expected %s %s ref=%s)",
                         txn_id, booking.id, got_amount, txn.get("currency"), txn.get("reference"),
                         expected, booking.currency, booking.reference)
            raise PricingError("Payment details mismatch — our team has been notified.")
        return _mark_due_schedule_paid(db, booking, txn_id)
    if outcome == "failed":
        booking.payment_status = "failed"
        db.commit()
        db.refresh(booking)
    return _confirm_resp(booking)


def confirm_bank_payment(db: Session, booking_id: str) -> S.MOTConfirmPaymentResponse:
    """Called by the return page (polling), the webhook, and the admin re-check."""
    booking = (db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id)
               .with_for_update().first())
    if not booking:
        raise PricingError("Booking not found.")
    return _sync_bank_payment(db, booking)


def handle_bank_payment_webhook(db: Session, raw_body: bytes, signature: Optional[str]) -> bool:
    """GP status_url notification. Signature is checked, then the status is
    re-fetched from GP rather than trusting the posted body."""
    from .integrations.globalpay_openbanking import GlobalPayOpenBankingClient
    if not GlobalPayOpenBankingClient.verify_signature(raw_body, signature):
        logger.warning("GP bank payment webhook rejected: bad or missing X-GP-Signature")
        return False
    try:
        txn_id = json.loads(raw_body).get("id")
    except ValueError:
        return False
    booking = (db.query(models.MOTBooking)
               .filter(models.MOTBooking.stripe_payment_intent_id == txn_id,
                       models.MOTBooking.payment_provider == BANK_PROVIDER)
               .first()) if txn_id else None
    if not booking:
        try:
            from .routers.v1.public_bookings import sync_public_bank_payment_by_txn
            if txn_id and sync_public_bank_payment_by_txn(db, txn_id):
                return True
        except Exception as err:
            logger.error("Error syncing public bank payment by webhook: %s", err)
        logger.warning("GP bank payment webhook for unknown transaction %s", txn_id)
        return True  # ack so GP stops retrying; nothing of ours to update
    confirm_bank_payment(db, booking.id)
    return True


# ── admin booking view ─────────────────────────────────────────────────────
def booking_admin_out(db: Session, b: models.MOTBooking) -> S.MOTBookingAdminOut:
    cfg = b.config
    return S.MOTBookingAdminOut(
        id=b.id, reference=b.reference, config_id=b.config_id,
        trip_title=cfg.title if cfg else None, trip_slug=cfg.slug if cfg else None,
        customer_name=b.customer_name, customer_email=b.customer_email, customer_phone=b.customer_phone,
        start_date=b.start_date, end_date=b.end_date, num_pax=b.num_pax, currency=b.currency or "EUR",
        land_price=b.land_price or 0.0, hotels_price=b.hotels_price or 0.0,
        flights_price=b.flights_price or 0.0, flight_fees_amount=getattr(b, "flight_fees_amount", 0.0) or 0.0,
        addons_price=b.addons_price or 0.0,
        pre_night_price=b.pre_night_price or 0.0, deposit_amount=b.deposit_amount or 0.0,
        duration_adjust_nights=getattr(b, "duration_adjust_nights", 0) or 0,
        duration_adjust_amount=getattr(b, "duration_adjust_amount", 0.0) or 0.0,
        co2_offset_amount=getattr(b, "co2_offset_amount", 0.0) or 0.0,
        discount_amount=b.discount_amount or 0.0, grand_total=b.grand_total or 0.0,
        due_now=b.due_now or 0.0, paid_amount=b.paid_amount or 0.0,
        pending_balance=b.pending_balance or 0.0,
        status=_enum_val(b.status, "DRAFT"), payment_status=b.payment_status or "pending",
        approval_status=getattr(b, "approval_status", None) or "pending",
        approved_at=getattr(b, "approved_at", None),
        admin_note=getattr(b, "admin_note", None),
        payment_plan=getattr(b, "payment_plan", None) or "deposit",
        auto_charge_enabled=bool(getattr(b, "auto_charge_enabled", False)),
        has_saved_card=bool(getattr(b, "stripe_payment_method_id", None)),
        payment_provider=getattr(b, "payment_provider", None),
        payment_reference=b.stripe_payment_intent_id if getattr(b, "payment_provider", None) else None,
        flight_needed=bool(b.flight_needed), flight_mode=getattr(b, "flight_mode", None),
        flight_notes=b.flight_notes,
        selected_package=_loads(getattr(b, "selected_package_json", None), None),
        selected_hotels=_loads(b.selected_hotels_json, []),
        selected_flights=_loads(b.selected_flights_json, None),
        passengers=_admin_passengers(b),
        room_selection=_loads(b.room_selection_json, None),
        schedule=[_schedule_out(s) for s in b.schedule],
        created_at=b.created_at,
        # Form fields 01/12
        payment_method=getattr(b, "payment_method", None),
        discount_code=getattr(b, "discount_code", None),
        source_language=getattr(b, "source_language", None),
        billing={
            col: getattr(b, col, None)
            for col in ("billing_name", "billing_vat_number", "billing_street", "billing_number", "billing_floor",
                        "billing_postal_code", "billing_city", "billing_province", "billing_country")
        },
        terms_accepted_at=getattr(b, "terms_accepted_at", None),
        privacy_consent_at=getattr(b, "privacy_consent_at", None),
        newsletter_opt_in=getattr(b, "newsletter_opt_in", None),
        addon_lines=[
            {"title": a.title, "quantity": a.quantity, "unit_price": a.unit_price, "line_total": a.line_total}
            for a in (getattr(b, "addon_lines", None) or [])
        ],
    )


def _admin_passengers(b: models.MOTBooking) -> list:
    """Travellers from mot_booking_passengers (one column per field); bookings
    made before that table existed fall back to passenger_details_json."""
    from .person_fields import age_on

    rows = list(getattr(b, "passengers", None) or [])
    if not rows:
        return _loads(b.passenger_details_json, [])
    start = b.start_date.date() if b.start_date else None
    out = []
    for p in rows:
        out.append({
            "first_name": p.first_name, "last_name": p.last_name, "email": p.email, "phone": p.phone,
            "passport_number": p.passport_number,
            "date_of_birth": p.date_of_birth.isoformat() if p.date_of_birth else None,
            "age": age_on(p.date_of_birth, start),
            "nationality": p.nationality,
            "address_street": p.address_street, "address_number": p.address_number,
            "address_floor": p.address_floor, "postal_code": p.postal_code, "city": p.city,
            "province": p.province, "country": p.country, "is_lead": bool(p.is_lead),
        })
    return out


def set_booking_approval(db: Session, booking_id: str, approved: bool,
                         note: Optional[str] = None) -> S.MOTBookingAdminOut:
    """Operator confirmation. `approved=True` marks the booking live; `False`
    declines it and cancels the reservation. Best-effort customer email."""
    booking = db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id).first()
    if not booking:
        raise PricingError("Booking not found.")
    booking.approval_status = "approved" if approved else "declined"
    booking.approved_at = datetime.now(timezone.utc)
    if note is not None:
        booking.admin_note = note
    if not approved:
        booking.status = models.MOTBookingStatus.CANCELLED
    db.commit()
    db.refresh(booking)
    try:
        from . import email_registry as reg
        if booking.customer_email:
            if approved:
                subject = f"Your trip {booking.reference or ''} is confirmed".strip()
                body = (f"Hello {booking.customer_name or ''},\n\n"
                        f"Good news — Artchitectours has confirmed your Make Your Own Trip "
                        f"reservation {booking.reference}.\n")
            else:
                subject = f"Update on your trip request {booking.reference or ''}".strip()
                body = (f"Hello {booking.customer_name or ''},\n\n"
                        f"Unfortunately we can't confirm your Make Your Own Trip request "
                        f"{booking.reference} as submitted.\n")
            if note:
                body += f"\nNote from our team:\n{note}\n"
            # Admin → Email templates (audit 30/11 B2); the text above is only the
            # fallback if the template registry can't be read.
            _send_registry_email(
                db, "mot_booking_approved" if approved else "mot_booking_declined", booking,
                {
                    "customer_name": booking.customer_name or "",
                    "first_name": (booking.customer_name or "").split(" ")[0],
                    "booking_ref": booking.reference or "",
                    "team_note": reg.team_note_html(note, booking.source_language),
                },
                subject, body,
            )
    except Exception as exc:  # noqa: BLE001 — email must never block the decision
        logger.warning("MOT approval email failed (%s): %s", booking_id, exc)
    return booking_admin_out(db, booking)


def mark_schedule_paid(db: Session, booking_id: str, row_id: str) -> S.MOTBookingAdminOut:
    booking = db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id).first()
    if not booking:
        raise PricingError("Booking not found.")
    row = next((s for s in booking.schedule if s.id == row_id), None)
    if not row:
        raise PricingError("Schedule row not found.")
    if row.status != models.MOTScheduleStatus.PAID:
        row.status = models.MOTScheduleStatus.PAID
        row.paid_at = datetime.now(timezone.utc)
        booking.paid_amount = round((booking.paid_amount or 0.0) + (row.amount or 0.0), 2)
        booking.pending_balance = round(max(0.0, (booking.grand_total or 0.0) - booking.paid_amount), 2)
        if booking.pending_balance <= 0.01:
            booking.status = models.MOTBookingStatus.FULLY_PAID
            booking.payment_status = "paid"
        elif booking.paid_amount > 0:
            booking.status = models.MOTBookingStatus.PAID_DEPOSIT
            booking.payment_status = "deposit_paid"
    db.commit()
    db.refresh(booking)
    return booking_admin_out(db, booking)


# ── installment reminder sweep (Celery beat) ──────────────────────────────
def run_schedule_reminders(db: Session, horizon_days: int = 5) -> dict:
    today = date.today()
    soon = today + timedelta(days=horizon_days)
    due = db.query(models.MOTPaymentSchedule).filter(
        models.MOTPaymentSchedule.status == models.MOTScheduleStatus.PENDING,
        models.MOTPaymentSchedule.due_date != None,  # noqa: E711
        models.MOTPaymentSchedule.due_date <= soon,
    ).all()
    reminded, overdue = 0, 0
    try:
        from .services import EmailService  # working outbound path (SMTP)
    except Exception:
        EmailService = None
    for s in due:
        b = s.mot_booking
        if s.due_date < today:
            s.status = models.MOTScheduleStatus.OVERDUE
            overdue += 1
        else:
            s.status = models.MOTScheduleStatus.DUE
        s.reminder_sent_at = datetime.now(timezone.utc)
        reminded += 1
        auto = bool(b and getattr(b, "auto_charge_enabled", False) and getattr(b, "stripe_payment_method_id", None))
        if EmailService and b and b.customer_email:
            try:
                due_dt = datetime.combine(s.due_date, datetime.min.time()) if s.due_date else None
                EmailService.send_payment_reminder(
                    db=db,
                    booking_id=b.id,
                    amount_due=s.amount,
                    due_date=due_dt,
                    currency=s.currency or b.currency or "EUR",
                    installment_name=s.name or "Installment",
                    is_auto_charge=auto,
                    pending_balance=b.pending_balance,
                    schedule_row_id=s.id,
                    booking_type="mot",
                    lang=b.source_language or "en",
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("MOT reminder email failed (%s): %s", b.id if b else "?", exc)
    db.commit()
    return {"processed": reminded, "overdue": overdue}


# ── automatic collection of the final / remaining installments ────────────────
def _recalc_booking_totals(booking: models.MOTBooking) -> None:
    paid = sum((s.amount or 0.0) for s in booking.schedule
               if s.status == models.MOTScheduleStatus.PAID)
    booking.paid_amount = round(paid, 2)
    booking.pending_balance = round(max(0.0, (booking.grand_total or 0.0) - booking.paid_amount), 2)
    if booking.pending_balance <= 0.01:
        booking.status = models.MOTBookingStatus.FULLY_PAID
        booking.payment_status = "paid"
    elif booking.paid_amount > 0:
        booking.status = models.MOTBookingStatus.PAID_DEPOSIT
        booking.payment_status = "deposit_paid"


def charge_schedule_row(db: Session, booking: models.MOTBooking,
                        s: models.MOTPaymentSchedule) -> tuple[bool, str]:
    """Off-session charge of one installment against the saved card.
    Idempotent per row (idempotency_key = mot-auto-<row id>)."""
    if s.status == models.MOTScheduleStatus.PAID:
        return True, "already paid"
    if not (booking.stripe_customer_id and booking.stripe_payment_method_id):
        return False, "no saved card on this booking"
    amount = round(float(s.amount or 0.0), 2)
    if amount <= 0.0:
        s.status = models.MOTScheduleStatus.PAID
        s.paid_at = datetime.now(timezone.utc)
        _recalc_booking_totals(booking)
        db.commit()
        return True, "zero amount"
    try:
        intent = StripeClient.create_payment_intent(
            amount_cents=int(round(amount * 100)),
            currency=(s.currency or booking.currency or "EUR"),
            metadata={"mot_booking_id": booking.id, "reference": booking.reference or "",
                      "schedule_row_id": s.id, "kind": "mot_installment"},
            idempotency_key=f"mot-auto-{s.id}",
            receipt_email=booking.customer_email,
            customer=booking.stripe_customer_id,
            payment_method=booking.stripe_payment_method_id,
            off_session=True,
            confirm=True,
        )
    except Exception as exc:  # noqa: BLE001 — Stripe CardError / auth-required / network
        logger.warning("MOT auto-charge failed for row %s (booking %s): %s", s.id, booking.id, exc)
        s.status = models.MOTScheduleStatus.OVERDUE
        s.reminder_sent_at = datetime.now(timezone.utc)
        db.commit()
        _notify_auto_charge_failed(db, booking, s, str(exc))
        return False, str(exc)

    if intent.get("status") == "succeeded":
        s.status = models.MOTScheduleStatus.PAID
        s.paid_at = datetime.now(timezone.utc)
        s.stripe_payment_intent_id = intent.get("payment_intent_id")
        _recalc_booking_totals(booking)
        db.commit()
        _notify_auto_charge_ok(db, booking, s)
        return True, "charged"

    # requires_action / processing / requires_payment_method → leave for retry
    s.status = models.MOTScheduleStatus.OVERDUE
    s.reminder_sent_at = datetime.now(timezone.utc)
    db.commit()
    _notify_auto_charge_failed(db, booking, s, f"payment {intent.get('status')}")
    return False, f"intent status {intent.get('status')}"


def _charge_vars(booking: models.MOTBooking, s: models.MOTPaymentSchedule) -> dict:
    return {
        "customer_name": booking.customer_name or "",
        "first_name": (booking.customer_name or "").split(" ")[0],
        "booking_ref": booking.reference or "",
        "installment_name": s.name or "installment",
        "amount": f"{s.currency} {s.amount:.2f}",
    }


def _notify_auto_charge_ok(db: Session, booking: models.MOTBooking, s: models.MOTPaymentSchedule) -> None:
    try:
        if booking.customer_email:
            _send_registry_email(
                db, "mot_installment_charged", booking,
                {**_charge_vars(booking, s), "balance_due": f"{booking.currency} {booking.pending_balance:.2f}"},
                f"Payment received for your trip {booking.reference or ''}".strip(),
                (f"Hello {booking.customer_name or ''},\n\n"
                 f"We've charged {s.currency} {s.amount:.2f} to your card for "
                 f"'{s.name or 'installment'}'.\n"
                 f"Remaining balance: {booking.currency} {booking.pending_balance:.2f}.\n\n"
                 f"Reference: {booking.reference}\n"),
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("MOT auto-charge receipt email failed (%s): %s", booking.id, exc)


def _notify_auto_charge_failed(db: Session, booking: models.MOTBooking, s: models.MOTPaymentSchedule,
                               reason: str) -> None:
    try:
        if booking.customer_email:
            _send_registry_email(
                db, "mot_installment_charge_failed", booking,
                {**_charge_vars(booking, s), "reason": reason},
                f"Action needed: payment for your trip {booking.reference or ''}".strip(),
                (f"Hello {booking.customer_name or ''},\n\n"
                 f"We couldn't automatically charge {s.currency} {s.amount:.2f} for "
                 f"'{s.name or 'installment'}' ({reason}).\n"
                 f"Please contact us to complete the payment or update your card.\n\n"
                 f"Reference: {booking.reference}\n"),
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("MOT auto-charge failure email failed (%s): %s", booking.id, exc)


def run_auto_charges(db: Session, grace_days: int = 0) -> dict:
    """Charge every due installment for card bookings the customer opted into
    auto-collection on. Meant to be hit once a day by an external scheduler
    (cron / Cloud Scheduler / GitHub Actions):

        POST /we-travel/api/v1/mot/admin/run-auto-charges
    """
    cutoff = date.today() - timedelta(days=max(0, grace_days))
    rows = (
        db.query(models.MOTPaymentSchedule)
        .join(models.MOTBooking, models.MOTPaymentSchedule.mot_booking_id == models.MOTBooking.id)
        .filter(
            models.MOTBooking.auto_charge_enabled == True,  # noqa: E712
            models.MOTBooking.stripe_payment_method_id != None,  # noqa: E711
            models.MOTBooking.stripe_customer_id != None,  # noqa: E711
            models.MOTBooking.status != models.MOTBookingStatus.CANCELLED,
            models.MOTPaymentSchedule.status.in_([
                models.MOTScheduleStatus.PENDING,
                models.MOTScheduleStatus.DUE,
                models.MOTScheduleStatus.OVERDUE,
            ]),
            models.MOTPaymentSchedule.due_date != None,  # noqa: E711
            models.MOTPaymentSchedule.due_date <= cutoff,
            models.MOTPaymentSchedule.amount > 0,
        )
        .order_by(models.MOTPaymentSchedule.due_date.asc())
        .all()
    )
    charged = failed = 0
    for s in rows:
        b = s.mot_booking
        if not b or b.approval_status == "declined":
            continue
        ok, _msg = charge_schedule_row(db, b, s)
        if ok:
            charged += 1
        else:
            failed += 1
    return {"candidates": len(rows), "charged": charged, "failed": failed}

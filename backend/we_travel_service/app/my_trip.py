"""Private "my trip" page of a booking (QA 12/12 #1).

The booking voucher email's "View Full Trip Itinerary" button opens
<TRIPS_SITE_URL>/my-trip/<token>; the website reads this module's payload
through GET /api/v1/public/my-trip/{token}. The token is the signed, private
link of public_urls.itinerary_token — no login, nothing indexed.

Make Your Own Trip bookings: the day-by-day programme of the trip with the
traveller's dates, the hotels, add-ons and flights they booked, and the
payment schedule.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session

from . import models
from .public_urls import parse_itinerary_token, site_url


def _loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return default
    return value if value is not None else default


def _day(value) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _iso(value) -> Optional[str]:
    d = _day(value)
    return d.isoformat() if d else None


def _status_value(value) -> str:
    return str(getattr(value, "value", value) or "").lower()


def _days(cfg: Optional[models.MOTTripConfig], overlay: Optional[dict], start: Optional[date], end: Optional[date]) -> list[dict]:
    if cfg is None:
        return []
    rows = sorted(cfg.itinerary or [], key=lambda d: d.day_number or 0)
    translated = {}
    for item in (overlay or {}).get("itinerary") or []:
        if isinstance(item, dict) and item.get("id"):
            translated[item["id"]] = item
    length = (end - start).days + 1 if start and end and end >= start else None
    out = []
    for row in rows:
        number = row.day_number or (len(out) + 1)
        tr = translated.get(row.id, {})
        on = start + timedelta(days=number - 1) if start and (length is None or number <= length) else None
        out.append({
            "day": number,
            "date": on.isoformat() if on else None,
            "title": tr.get("title") or row.title or "",
            "body": tr.get("body") or row.body or "",
            "imageUrl": row.image_url or None,
        })
    return out


def _hotels(booking: models.MOTBooking, start: Optional[date]) -> list[dict]:
    out = []
    cursor = start
    for h in _loads(booking.selected_hotels_json, []):
        if not isinstance(h, dict):
            continue
        nights = int(h.get("nights") or 0) or 1
        check_in = cursor
        check_out = cursor + timedelta(days=nights) if cursor else None
        cursor = check_out
        out.append({
            "city": h.get("city") or "",
            "name": h.get("name") or h.get("hotel_name") or "",
            "nights": nights,
            "stars": h.get("stars"),
            "board": h.get("board"),
            "imageUrl": h.get("image_url"),
            "checkIn": check_in.isoformat() if check_in else None,
            "checkOut": check_out.isoformat() if check_out else None,
            # "Book your own hotel" nights carry no hotel name.
            "ownHotel": not (h.get("name") or h.get("hotel_name")),
        })
    return out


def _flights(booking: models.MOTBooking) -> Optional[dict]:
    data = _loads(booking.selected_flights_json, None)
    if not isinstance(data, dict):
        return None

    def leg(raw) -> Optional[dict]:
        if not isinstance(raw, dict):
            return None
        dep, arr = raw.get("departure") or {}, raw.get("arrival") or {}
        return {
            "from": dep.get("iata") or raw.get("origin"),
            "to": arr.get("iata") or raw.get("destination"),
            "departure": dep.get("at"),
            "arrival": arr.get("at"),
            "flightNumber": raw.get("flight_number"),
        }

    return {
        "airline": data.get("airline"),
        "pnr": data.get("pnr"),
        "outbound": leg(data.get("outbound")),
        "inbound": leg(data.get("inbound") or data.get("return")),
    }


def mot_itinerary(db: Session, booking: models.MOTBooking, lang: Optional[str] = None) -> dict:
    cfg = booking.config or (
        db.query(models.MOTTripConfig).filter(models.MOTTripConfig.id == booking.config_id).first()
        if booking.config_id else None
    )
    overlay = None
    want = (lang or booking.source_language or "en").lower()[:2]
    if cfg is not None and want != "en":
        try:
            from .utils.mot_translation import get_ready_mot_overlay

            # Only the stored translation: never machine-translate on a page view.
            overlay = get_ready_mot_overlay(db, cfg.id, want)
        except Exception:  # noqa: BLE001
            overlay = None
    start, end = _day(booking.start_date), _day(booking.end_date)
    currency = booking.currency or "EUR"
    return {
        "kind": "mot",
        "reference": booking.reference or booking.id[:8].upper(),
        "status": _status_value(booking.status),
        "approval": booking.approval_status or "pending",
        "language": want,
        "customerName": booking.customer_name or "",
        "tripTitle": ((overlay or {}).get("title") or (cfg.title if cfg else None) or "Your trip"),
        "destination": ((overlay or {}).get("destination") or (cfg.destination if cfg else None) or ""),
        "heroImage": cfg.hero_image if cfg else None,
        "tripUrl": site_url(f"/make-your-own-trip/{cfg.slug}") if cfg and cfg.slug else None,
        "startDate": start.isoformat() if start else None,
        "endDate": end.isoformat() if end else None,
        "travelers": booking.num_pax or 1,
        "days": _days(cfg, overlay, start, end),
        "hotels": _hotels(booking, start),
        "addons": [
            {"name": a.title or "", "quantity": a.quantity or 1}
            for a in (booking.addon_lines or [])
        ],
        "flights": _flights(booking),
        "payments": {
            "currency": currency,
            "grandTotal": round(booking.grand_total or 0.0, 2),
            "paid": round(booking.paid_amount or 0.0, 2),
            "balance": round(booking.pending_balance or 0.0, 2),
            "schedule": [
                {
                    "name": s.name or "",
                    "dueDate": _iso(s.due_date),
                    "amount": round(s.amount or 0.0, 2),
                    "status": _status_value(s.status),
                }
                for s in sorted(booking.schedule or [], key=lambda r: r.sort_order or 0)
            ],
        },
    }


def itinerary_for_token(db: Session, token: str, lang: Optional[str] = None) -> Optional[dict]:
    """Payload of the booking behind a valid token, or None (bad token, unknown
    or cancelled booking — the page then says the link is not valid)."""
    parsed = parse_itinerary_token(token)
    if parsed is None:
        return None
    kind, booking_id = parsed
    if kind != "mot":
        return None
    booking = db.query(models.MOTBooking).filter(models.MOTBooking.id == booking_id).first()
    if booking is None or booking.status == models.MOTBookingStatus.CANCELLED:
        return None
    return mot_itinerary(db, booking, lang)

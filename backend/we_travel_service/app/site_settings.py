"""Site-wide settings edited in Admin → Company & email settings
(client feedback 27/10, B2–B4 and the reviews order of item 6.2).

Stored as JSON per key in we_travel.site_settings; every key has defaults, so
an empty table behaves exactly like before.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from . import models

logger = logging.getLogger(__name__)

DEFAULTS: dict = {
    # One company-details setting used by the footer of every automatic email.
    # Current values are the ones the emails used before (email_templates.py).
    "company": {
        "name": "Artchitectours",
        "legalName": "Artchitectours S.L.",
        "phone": "+34 93 178 00 20",
        "email": "info@artchitectours.com",
        "address": "C/ Cifuentes 25, 08031 Barcelona, Spain",
        "website": "https://www.artchitectourstravel.com",
        "license": "Official License: GC-002758 · Licensed & Insured Architectural Travel Operator",
        # QA 12/12 batch 2 #7: THE travel agency licence number, one value for
        # the whole platform (Trips footer, Legal note, About → Booking
        # conditions, email footer). Empty = not decided yet: every place keeps
        # the number it shows today (they disagree: GC-002148 footer / Legal
        # note, GC-002939 booking conditions, GC-002758 emails).
        "licenceNumber": "",
    },
    "notifications": {"teamEmails": ["info@artchitectours.com"]},
    # Payment / pre-departure reminders stay OFF until the client confirms.
    "reminders": {"paymentEnabled": False, "departureEnabled": False},
    # showTourReviews: also show the Tours site testimonials (tours.reviews)
    # in the trips Reviews section. Client request 06/12 ("display only travel
    # reviews"): OFF by default. It replaces the 03/12 key includeTourReviews
    # (default on), so a value saved under the old default is not carried over.
    "reviews": {"order": "newest", "showTourReviews": False},
    # Booking defaults (platform tests 25/11 #2.15): the lead time and the
    # cancellation table of the Booking conditions, prefilled on new trips and
    # "Make your own trip" trips, and shown on trip pages without their own policy.
    "booking": {
        "leadDays": 90,
        # Regular bookings: the remaining balance is due this many days before
        # departure (the deposit is due at booking). Stored on
        # bookings.balance_due_date at creation (client feedback 26/11).
        "balanceDueDays": 30,
        "cancellationTerms": [
            {"period": "More than 90 days", "charge": "15%"},
            {"period": "65 to 90 days", "charge": "25%"},
            {"period": "32 to 64 days", "charge": "75%"},
            {"period": "15 to 31 days", "charge": "85%"},
            {"period": "7 to 14 days", "charge": "95%"},
            {"period": "Less than 7 days", "charge": "100%"},
        ],
        "cancellationNote": (
            "*Once air tickets are issued, they will generate 100% of the expenses, unless the rate "
            "permits changes or full/partial refunds under service provider conditions."
        ),
        # QA 12/12 #3: the travel insurance clauses PDF linked from the
        # insurance add-on of the booking forms. Empty = no link ("clauses
        # available on request").
        "insuranceClausesUrl": "",
    },
}

_cache: dict = {}
_cache_lock = threading.Lock()
_TTL = 60.0


def _merge(key: str, value) -> dict:
    base = dict(DEFAULTS.get(key, {}))
    if isinstance(value, dict):
        base.update({k: v for k, v in value.items() if v is not None})
    return base


def get_setting(db: Optional[Session], key: str) -> dict:
    """Setting value with defaults filled in (cached for a minute)."""
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < _TTL:
            return dict(hit[1])
    own = db is None
    if own:
        from .db_config import SessionLocal

        db = SessionLocal()
    try:
        row = db.query(models.SiteSetting).filter(models.SiteSetting.key == key).first()
        value = _merge(key, json.loads(row.value_json) if row and row.value_json else {})
    except Exception:  # noqa: BLE001 — table missing / DB down: defaults
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        value = _merge(key, {})
    finally:
        if own:
            db.close()
    with _cache_lock:
        _cache[key] = (now, value)
    return dict(value)


def set_setting(db: Session, key: str, value: dict) -> dict:
    clean = _validate(key, value or {})
    row = db.query(models.SiteSetting).filter(models.SiteSetting.key == key).first()
    if row is None:
        row = models.SiteSetting(key=key, value_json="{}")
        db.add(row)
    row.value_json = json.dumps(clean, ensure_ascii=False)
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    with _cache_lock:
        _cache.pop(key, None)
    return _merge(key, clean)


def _validate(key: str, value: dict) -> dict:
    if key == "company":
        return {k: str(value.get(k) or "").strip()[:300] for k in DEFAULTS["company"]}
    if key == "notifications":
        emails = []
        for e in value.get("teamEmails") or []:
            e = str(e or "").strip()
            if e and "@" in e and e not in emails:
                emails.append(e[:200])
        return {"teamEmails": emails}
    if key == "reminders":
        return {"paymentEnabled": bool(value.get("paymentEnabled")), "departureEnabled": bool(value.get("departureEnabled"))}
    if key == "reviews":
        return {
            "order": "manual" if value.get("order") == "manual" else "newest",
            "showTourReviews": value.get("showTourReviews") is True,
        }
    if key == "booking":
        return normalize_booking(value)
    raise ValueError("Unknown setting")


def _clean_terms(rows) -> list:
    out = []
    for row in rows or []:
        if isinstance(row, dict):
            period = str(row.get("period") or "").strip()[:120]
            charge = str(row.get("charge") or "").strip()[:120]
        elif isinstance(row, str) and row.strip():
            # "More than 90 days - 15% of the price" (MOT / older free-text lines)
            parts = [p.strip() for p in row.split(" - ", 1)]
            period, charge = (parts[0][:120], parts[1][:120]) if len(parts) == 2 else (row.strip()[:120], "")
        else:
            continue
        if period or charge:
            out.append({"period": period, "charge": charge})
    return out[:40]


def normalize_booking(value: dict) -> dict:
    """Validated booking defaults / per-trip booking policy."""
    value = value or {}
    try:
        lead = int(value.get("leadDays"))
    except (TypeError, ValueError):
        lead = DEFAULTS["booking"]["leadDays"]
    try:
        balance_days = int(value.get("balanceDueDays"))
    except (TypeError, ValueError):
        balance_days = DEFAULTS["booking"]["balanceDueDays"]
    return {
        "leadDays": max(0, min(lead, 730)),
        "balanceDueDays": max(0, min(balance_days, 365)),
        "cancellationTerms": _clean_terms(value.get("cancellationTerms")),
        "cancellationNote": str(value.get("cancellationNote") or "").strip()[:1000],
        "insuranceClausesUrl": _document_url(value.get("insuranceClausesUrl")),
    }


def _document_url(value) -> str:
    """An uploaded document's URL: absolute http(s) or a site path ("/…").
    Anything else (javascript:, data:, relative junk) is dropped."""
    url = str(value or "").strip()[:1000]
    if url.lower().startswith(("https://", "http://")) or (url.startswith("/") and not url.startswith("//")):
        return url
    return ""


def insurance_clauses_url(db: Optional[Session] = None) -> Optional[str]:
    """Site settings → Booking defaults → insurance clauses PDF, or None."""
    return _document_url(booking_defaults(db).get("insuranceClausesUrl")) or None


def booking_defaults(db: Optional[Session] = None) -> dict:
    return get_setting(db, "booking")


def balance_due_days(db: Optional[Session] = None) -> int:
    """Days before departure the remaining balance of a regular booking is due
    (Site settings → booking.balanceDueDays, default 30)."""
    try:
        return max(0, int(booking_defaults(db).get("balanceDueDays", DEFAULTS["booking"]["balanceDueDays"])))
    except (TypeError, ValueError):
        return DEFAULTS["booking"]["balanceDueDays"]


def compute_balance_due_date(departure, booked_on: Optional[date] = None, db: Optional[Session] = None) -> Optional[date]:
    """Balance due date for a regular booking: departure − balance_due_days(),
    but never before the booking date (late bookings owe everything at once).
    ``departure`` may be a date or datetime; returns None when it is unknown."""
    if departure is None:
        return None
    dep = departure.date() if isinstance(departure, datetime) else departure
    due = dep - timedelta(days=balance_due_days(db))
    booked = booked_on or date.today()
    return max(due, booked)


def cancellation_lines(terms: list, note: Optional[str] = None) -> list:
    """Cancellation table as text lines ("More than 90 days - 15%"), for the
    "Make your own trip" terms list and other plain-text consumers."""
    lines = []
    for row in _clean_terms(terms):
        lines.append(" - ".join(x for x in (row["period"], row["charge"]) if x))
    if note and str(note).strip():
        lines.append(str(note).strip())
    return lines


def team_emails() -> list:
    return list(get_setting(None, "notifications").get("teamEmails") or [])


def company() -> dict:
    return get_setting(None, "company")


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def club_recipients(db: Optional[Session] = None) -> list:
    """Who receives the Club membership applications (QA 12/12 #2): Admin →
    Content → Architecture Trips CLUB → "Membership applications — recipients"
    (CMS section ``membership_recipients``, English body, one email per line).
    Empty / unreadable = the team emails (Admin → Company & email settings)."""
    own = db is None
    if own:
        from .db_config import SessionLocal

        db = SessionLocal()
    try:
        page = db.query(models.CmsPage).filter(models.CmsPage.slug == "club").first()
        section = None
        if page is not None:
            section = (
                db.query(models.CmsSection)
                .filter(models.CmsSection.page_id == page.id, models.CmsSection.section_key == "membership_recipients")
                .first()
            )
        text = ""
        if section is not None:
            eng = (
                db.query(models.CmsSectionTranslation)
                .filter(models.CmsSectionTranslation.section_id == section.id, models.CmsSectionTranslation.language == "ENG")
                .first()
            )
            text = (eng.body if eng is not None and eng.body is not None else section.body) or ""
        emails = []
        for e in _EMAIL.findall(text):
            if e.lower() not in [x.lower() for x in emails]:
                emails.append(e)
        return emails or team_emails()
    except Exception:  # noqa: BLE001 - never lose an application over the setting
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return team_emails()
    finally:
        if own:
            db.close()


_LICENCE_CODE = re.compile(r"\b[A-Z]{1,4}-\d{3,}\b")


def licence_number(db: Optional[Session] = None) -> str:
    """The licence number set in Admin → Company & email settings ("" = unset)."""
    return str(get_setting(db, "company").get("licenceNumber") or "").strip()


def with_licence_number(text: str, number: Optional[str] = None) -> str:
    """``text`` with its licence code (e.g. GC-002758) replaced by the global
    licence number, when one is set; ``{licence}`` is replaced too."""
    number = (number if number is not None else licence_number()).strip()
    if not number or not isinstance(text, str):
        return text
    text = re.sub(r"\{licen[cs]e\}", number, text, flags=re.IGNORECASE)
    return _LICENCE_CODE.sub(number, text)


# ───────────────────────────────────────────── reminders preview

def upcoming_reminders(db: Session, days: int = 60) -> list:
    """Bookings that would get a payment or pre-departure reminder in the next
    ``days`` days, with the date it would be sent (same rules as the senders in
    services.EmailService: balance due on the booking's balance_due_date — departure
    − booking.balanceDueDays, never before the booking date — reminder 7 days
    before that; pre-departure 7 days before departure)."""
    today = date.today()
    horizon = today + timedelta(days=days)
    out = []

    def sent(booking_id: str, ntype: str, ref: Optional[str] = None) -> bool:
        q = db.query(models.BookingNotification).filter(
            models.BookingNotification.booking_id == booking_id,
            models.BookingNotification.notification_type == ntype,
            models.BookingNotification.status == "sent",
        )
        if ref is not None:
            q = q.filter(models.BookingNotification.reference_id == ref)
        return q.first() is not None

    bookings = db.query(models.Booking).filter(models.Booking.status == models.BookingStatus.CONFIRMED).all()
    for b in bookings:
        tour = db.query(models.Tour).filter(models.Tour.id == b.tour_id).first() if b.tour_id else None
        if not tour or not tour.departure_date:
            continue
        trip = db.query(models.Trip).filter(models.Trip.id == tour.trip_id).first() if tour.trip_id else None
        user = db.query(models.User).filter(models.User.id == b.customer_id).first() if b.customer_id else None
        dep = tour.departure_date.date() if hasattr(tour.departure_date, "date") else tour.departure_date
        base = {
            "bookingId": b.id,
            "bookingRef": f"#{b.id[:8].upper()}",
            "tripName": trip.title if trip else "",
            "contactName": getattr(user, "full_name", None) or "",
            "contactEmail": getattr(user, "email", None) or "",
            "currency": "EUR",
        }
        if (b.balance_due or 0) > 0:
            # cf261126 payments: the stored balance due date, not a fixed 30 days.
            due = getattr(b, "balance_due_date", None) or compute_balance_due_date(
                dep, b.created_at.date() if getattr(b, "created_at", None) else None, db
            )
            if isinstance(due, datetime):
                due = due.date()
            send_on = due - timedelta(days=7)
            if today <= send_on <= horizon:
                ref = f"regular-balance-{b.id}-{due.strftime('%Y%m%d')}"
                out.append({**base, "type": "payment", "sendOn": send_on.isoformat(), "dueDate": due.isoformat(),
                            "amount": round(float(b.balance_due or 0), 2), "alreadySent": sent(b.id, "payment_reminder", ref)})
        send_on = dep - timedelta(days=7)
        if today <= send_on <= horizon:
            out.append({**base, "type": "departure", "sendOn": send_on.isoformat(), "dueDate": dep.isoformat(),
                        "amount": None, "alreadySent": sent(b.id, "departure_reminder_7d")})
    out.sort(key=lambda r: (r["sendOn"], r["type"]))
    return out

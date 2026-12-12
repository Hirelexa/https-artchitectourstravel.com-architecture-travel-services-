"""When online booking of a departure closes, and whether a deposit still
makes sense — ONE rule for the API's validation and the public payloads
(QA 12/12 #4). The trips website has the same rule in src/lib/bookingWindow.ts.

* A departure closes `lead_days` before it leaves: closes_on = departure − lead.
  Booking is still possible ON that day and closed from the day after
  (today > closes_on). Same as the long-standing backend check
  `departure < today + lead → refused`.
* "Today" is the calendar day in Europe/Madrid (next_departures.company_today),
  never the server's UTC date: around midnight the two differ by a day.
* Deposit: the balance is due `balance_due_days` before departure
  (Site settings → Booking defaults). When that day is today or already past,
  there is nothing left to pay "later": the whole amount is due now.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Optional

from .next_departures import company_today

# Deposit per traveller when the package has none of its own (the booking
# endpoint charges it; the public trip payload sends it so the booking page
# shows the same amount — it used to show its own 25 % / €100–300 guess).
FALLBACK_DEPOSIT_PER_TRAVELER = 500.0


def as_date(value) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None


def closes_on(departure, lead_days) -> Optional[date]:
    """Last day online booking is open (the departure day itself when there is
    no lead time), or None when the departure date is unknown."""
    dep = as_date(departure)
    if dep is None:
        return None
    try:
        lead = max(0, int(lead_days or 0))
    except (TypeError, ValueError):
        lead = 0
    return dep - timedelta(days=lead)


def closes_on_iso(departure, lead_days) -> Optional[str]:
    d = closes_on(departure, lead_days)
    return d.isoformat() if d else None


def is_closed(departure, lead_days, today: Optional[date] = None) -> bool:
    last = closes_on(departure, lead_days)
    return last is not None and (today or company_today()) > last


def balance_due_on(departure, balance_due_days) -> Optional[date]:
    dep = as_date(departure)
    if dep is None:
        return None
    try:
        days = max(0, int(balance_due_days or 0))
    except (TypeError, ValueError):
        days = 0
    return dep - timedelta(days=days)


def deposit_allowed(departure, balance_due_days, today: Optional[date] = None) -> bool:
    """False when the balance would already be due (due date today or past)."""
    due = balance_due_on(departure, balance_due_days)
    return due is None or due > (today or company_today())

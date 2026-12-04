"""Booking calendar of a city tour (client feedback 04/12/2026, "Book Now":
open or close specific dates for each tour from the admin panel).

Everything lives in the tour's ``trip_metadata`` (Admin → Tours → Manage Tour →
Dates & Schedule), so no database migration is needed:

    operating_days  ["mon", …]       weekly days the tour runs (empty = every day)
    departures      [{"date": …}]   specific departure dates; when present only
                                     these dates are offered (existing behaviour)
    open_dates      ["YYYY-MM-DD"]  NEW — opened by hand although the weekly days
                                     or the departure list would not offer them
    closed_dates    ["YYYY-MM-DD"]  NEW — closed by hand; never bookable

A day's status, first match wins:

    notice          before today + lead days (20 for tours, unchanged)
    closed          in closed_dates
    open            in open_dates
    not_scheduled   departures configured and the day is not one of them
    not_operating   operating_days configured and the weekday is not one of them
    available

Only "open" and "available" are bookable. The Tours site applies the same
rules (TourBookingModal / lib/tours/availability.ts) and so does the admin
calendar preview; the public booking endpoint enforces them server-side.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Iterable, Optional

TOUR_LEAD_DAYS = 20
WEEKDAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # date.weekday() order
BOOKABLE = frozenset({"available", "open"})
RULE_CLOSED = frozenset({"closed", "not_scheduled", "not_operating"})

_ISO = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})")
_SLASHED = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


def parse_day(value) -> Optional[date]:
    """YYYY-MM-DD (also the date part of an ISO datetime) or the legacy
    MM/DD/YYYY the Tours site already accepted for departures."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    try:
        m = _ISO.match(text)
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = _SLASHED.match(text)
        if m:
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None
    return None


def _days(values: Iterable) -> set[date]:
    out = set()
    for v in values or []:
        d = parse_day(v.get("date") if isinstance(v, dict) else v)
        if d:
            out.add(d)
    return out


def _list(meta: dict, key: str) -> list:
    value = (meta or {}).get(key)
    return value if isinstance(value, list) else []


def operating_days(meta: dict) -> list[str]:
    keys = {str(k).strip().lower()[:3] for k in _list(meta, "operating_days")}
    return [k for k in WEEKDAY_KEYS if k in keys]


def day_status(meta: dict, day: date, today: date, lead_days: int = TOUR_LEAD_DAYS) -> str:
    if day < today + timedelta(days=lead_days):
        return "notice"
    if day in _days(_list(meta, "closed_dates")):
        return "closed"
    if day in _days(_list(meta, "open_dates")):
        return "open"
    departures = _days(_list(meta, "departures"))
    if departures and day not in departures:
        return "not_scheduled"
    weekly = operating_days(meta)
    if weekly and WEEKDAY_KEYS[day.weekday()] not in weekly:
        return "not_operating"
    return "available"


def public_rules(meta: dict, today: date, lead_days: int = TOUR_LEAD_DAYS) -> dict:
    """What the booking calendar needs, fresh (GET /public/bookings/availability/…).
    Departures are all returned: their mere presence restricts the calendar."""
    def iso(days: set[date], since: Optional[date] = None) -> list[str]:
        return sorted(d.isoformat() for d in days if since is None or d >= since)

    return {
        "leadDays": lead_days,
        "today": today.isoformat(),
        "earliestDate": (today + timedelta(days=lead_days)).isoformat(),
        "operatingDays": operating_days(meta),
        "departures": iso(_days(_list(meta, "departures"))),
        "openDates": iso(_days(_list(meta, "open_dates")), today),
        "closedDates": iso(_days(_list(meta, "closed_dates")), today),
    }

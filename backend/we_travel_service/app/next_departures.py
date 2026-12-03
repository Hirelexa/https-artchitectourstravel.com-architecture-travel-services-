"""Next departures (client feedback 02/12 §1.4).

"This section should only show NEXT DEPARTURES, meaning trips with a future
scheduled date." The rule lives here, in one place, and is applied at the
query level by ``GET /public/tours?upcoming=true`` (routers/v1/public_tours.py).
The Trips site re-checks the same rule on what it receives
(grid-journey ``src/lib/nextDepartures.ts``).

A trip is a next departure when it has a scheduled departure dated strictly
after today, "today" being the calendar day in Europe/Madrid (the company's
timezone, also used for the DD/MM/YYYY dates of the emails):

- departures = the trip's bookable Tour rows (status scheduled / confirmed —
  the ones the public payload exposes) and the dates of the Manage Tour >
  Schedule editor (``trip_metadata.departures``);
- a cancelled departure never counts (Tour rows with status "cancelled" are not
  bookable; a schedule-editor date that was cancelled as a Tour row, or that
  carries status "cancelled", is dropped too);
- a departure dated today or earlier, or with a missing / invalid date, never
  counts (the estimated "months" marketing date is never a departure);
- a trip with no future departure scheduled falls back to its own start date
  (the trip dates of the Create Trip wizard, shown on the public card in that
  case), unless that date belongs to a cancelled departure;
- catalogue trips (no dates by definition) and past / completed trips
  (``crud.trip_type_of``) are never next departures. Non-public trips (draft,
  archived, cancelled, deactivated, private) are already left out by
  ``PublicTourCRUD.list_public_trips``.

Trips are sorted by their next departure, soonest first.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable, List, Optional, Tuple

from . import schemas
from .crud import _parse_trip_metadata, _trip_departures, trip_type_of

COMPANY_TIMEZONE = "Europe/Madrid"


# ── Company "today" ──────────────────────────────────────────────────────────
def _last_sunday(year: int, month: int) -> date:
    last = (date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - 6) % 7)


def _madrid_offset(now_utc: datetime) -> timedelta:
    """CET / CEST without a tz database (python:slim images may ship none):
    EU summer time runs from 01:00 UTC on the last Sunday of March to 01:00 UTC
    on the last Sunday of October."""
    start = datetime.combine(_last_sunday(now_utc.year, 3), time(1), tzinfo=timezone.utc)
    end = datetime.combine(_last_sunday(now_utc.year, 10), time(1), tzinfo=timezone.utc)
    return timedelta(hours=2 if start <= now_utc < end else 1)


def company_today(now: Optional[datetime] = None) -> date:
    """Today's calendar day in Europe/Madrid (``now`` defaults to the current instant;
    a naive ``now`` is taken as UTC)."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    try:
        from zoneinfo import ZoneInfo

        return now.astimezone(ZoneInfo(COMPANY_TIMEZONE)).date()
    except Exception:  # noqa: BLE001 - no tz database: the EU rule by hand
        now_utc = now.astimezone(timezone.utc)
        return (now_utc + _madrid_offset(now_utc)).date()


# ── Departures ───────────────────────────────────────────────────────────────
def parse_day(value) -> Optional[date]:
    """A stored date ("YYYY-MM-DD…", date or datetime) → its calendar day, else None.

    Datetimes keep the day they are stored with, exactly like the public
    payload's ``departures[].date`` (crud._trip_departures), so the section and
    the trip page always agree on a departure's day."""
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


def _status(value) -> str:
    return str(getattr(value, "value", value) or "").strip().lower()


def _cancelled_days(trip, metadata: dict) -> set:
    days = set()
    for tour in getattr(trip, "tours", None) or []:
        if _status(getattr(tour, "status", None)) == "cancelled":
            day = parse_day(getattr(tour, "departure_date", None))
            if day:
                days.add(day)
    for md in metadata.get("departures") or []:
        if isinstance(md, dict) and _status(md.get("status")) == "cancelled":
            day = parse_day(md.get("date"))
            if day:
                days.add(day)
    return days


def future_departures(departures: Iterable[dict], today: date, cancelled: Iterable[date] = ()) -> List[dict]:
    """Public departures (crud._trip_departures shape) dated strictly after
    ``today``, soonest first. A schedule-editor date (no Tour row) that was
    cancelled is dropped."""
    cancelled = set(cancelled)
    out = []
    for dep in departures or []:
        day = parse_day(dep.get("date"))
        if day is None or day <= today:
            continue
        if not dep.get("tourId") and day in cancelled:
            continue
        out.append({**dep, "date": day.isoformat()})
    out.sort(key=lambda d: d["date"])
    return out


def next_departure(trip, today: date, metadata: Optional[dict] = None) -> Optional[Tuple[str, Optional[str]]]:
    """(departure, return) ISO days of the trip's next departure, or None when the
    trip is not a next departure (see the module docstring for the rule)."""
    metadata = metadata if metadata is not None else _parse_trip_metadata(trip)
    departures = _trip_departures(trip)
    if trip_type_of(trip, metadata, departures) != "open":
        return None
    cancelled = _cancelled_days(trip, metadata)
    upcoming = future_departures(departures, today, cancelled)
    if upcoming:
        first = upcoming[0]
        ret = parse_day(first.get("returnDate"))
        return first["date"], ret.isoformat() if ret else None
    start = parse_day(getattr(trip, "start_date", None))
    if start is None or start <= today or start in cancelled:
        return None
    end = parse_day(getattr(trip, "end_date", None))
    return start.isoformat(), end.isoformat() if end and end >= start else None


def select_upcoming(trips: Iterable, today: date) -> List[Tuple[object, Tuple[str, Optional[str]]]]:
    """[(trip, (departure, return))] for the trips that are next departures,
    sorted by next departure (then title, for a stable order)."""
    picked = []
    for trip in trips:
        nxt = next_departure(trip, today)
        if nxt:
            picked.append((trip, nxt))
    picked.sort(key=lambda p: (p[1][0], str(getattr(p[0], "title", "") or "").lower(), str(getattr(p[0], "slug", "") or "")))
    return picked


def apply_to_item(item: dict, trip, nxt: Tuple[str, Optional[str]], today: date) -> dict:
    """Public list item of a next-departure trip: only its future departures,
    plus ``nextDepartureDate`` / ``nextReturnDate``."""
    metadata = _parse_trip_metadata(trip)
    item["departures"] = future_departures(item.get("departures") or [], today, _cancelled_days(trip, metadata))
    item["nextDepartureDate"], item["nextReturnDate"] = nxt
    return item


# ── Response models (the default list response is unchanged) ─────────────────
class PublicUpcomingTourListItem(schemas.PublicTourListItem):
    # ISO day (YYYY-MM-DD) of the trip's next departure, strictly after today
    # (Europe/Madrid); nextReturnDate is that departure's return day, if known.
    nextDepartureDate: str
    nextReturnDate: Optional[str] = None


class PublicUpcomingTourListResponse(schemas.PublicTourListResponse):
    data: List[PublicUpcomingTourListItem]

"""Servivuelo / Aramix flight search for the "Customize & Book This Trip" (MOT)
wizard — Single-flight and Multi-destination.

Delegates to the real Aramix SOAP engine (`AirAvailSearch` /
`AirAvailMultiSegmentSearch`, TEST endpoint by default) via `FlightSearchService`,
then flattens each persisted offer to the flat card shape the MOT wizard renders.
Every card carries `offer_id` + `search_id` so MOT checkout can create a real
`flight_bookings` row without re-searching.

Return shape: {flights, alternatives, message, search_id}
  * flights       — matches the exact criteria
  * alternatives  — shown when the strict search is empty (e.g. direct-only had
                    no result, so we retried without it)
  * message       — set only when nothing at all is available

If Aramix is unconfigured / unreachable every list is empty and `message`
explains why — the MOT price flow tolerates zero flights and never blocks.
"""
import json
import logging
from datetime import date
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

MAX_CARDS = 40  # the wizard shows a short pick-list, not a full GDS dump


def _segs(offer) -> list:
    raw = getattr(offer, "segments_json", None)
    try:
        data = json.loads(raw) if isinstance(raw, str) else (raw or [])
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _seg_at(offer, idx: int, key: str, default=None):
    segs = _segs(offer)
    if -len(segs) <= idx < len(segs):
        return segs[idx].get(key, default)
    return default


def _bag_summary(offer) -> str:
    try:
        data = offer.baggage_json
        data = json.loads(data) if isinstance(data, str) else (data or [])
        if isinstance(data, list) and data and data[0].get("summary"):
            return data[0]["summary"]
    except Exception:
        pass
    return "See fare rules"


def _get_booked_seats_map(db) -> Dict[str, int]:
    """Returns a dict mapping a flight's identity key — and, as fallbacks, its
    offer_id and a flight_number+departure_time text key — to total seats
    booked across active bookings.

    Keying primarily by `flight_identity_key` (not by offer_id) matters: every
    flight search mints brand-new `flight_offers` rows, so two users searching
    the same route at the same time each get a *different* offer_id for the
    *same physical flight*. Aggregating by offer_id alone made concurrent
    bookings against sibling offer rows invisible to each other. Resolving
    every offer_id back to its shared identity key (`FlightOfferCRUD.
    identity_keys_for_offer_ids`) folds those together correctly.
    """
    booked_map: Dict[str, int] = {}
    if not db:
        return booked_map
    try:
        from ..models import MOTBooking, MOTBookingStatus, FlightBooking, FlightBookingStateEnum
        from ..flights_crud import FlightOfferCRUD

        pax_by_offer_id: Dict[str, int] = {}
        text_key_pax: Dict[str, int] = {}

        # 1. MOT bookings (any active state)
        mot_bookings = db.query(MOTBooking).filter(
            MOTBooking.selected_flights_json.isnot(None),
            MOTBooking.status != MOTBookingStatus.CANCELLED
        ).all()
        for b in mot_bookings:
            try:
                f_data = json.loads(b.selected_flights_json) if isinstance(b.selected_flights_json, str) else (b.selected_flights_json or {})
                pax = int(b.num_pax or 1)
                if isinstance(f_data, dict):
                    off_id = f_data.get("offer_id")
                    if off_id:
                        pax_by_offer_id[str(off_id)] = pax_by_offer_id.get(str(off_id), 0) + pax
                    f_num = f_data.get("flight_number") or f_data.get("airline")
                    dep = f_data.get("departure_time")
                    if f_num and dep:
                        tkey = f"{str(f_num).strip().upper()}_{str(dep).strip()}"
                        text_key_pax[tkey] = text_key_pax.get(tkey, 0) + pax
            except Exception:
                pass

        # 2. Direct FlightBookings (active)
        f_bookings = db.query(FlightBooking).filter(
            FlightBooking.state.notin_([FlightBookingStateEnum.CANCELLED, FlightBookingStateEnum.FAILED])
        ).all()
        for fb in f_bookings:
            try:
                if fb.offer_id:
                    pax_cnt = len(fb.travelers) if fb.travelers else 1
                    pax_by_offer_id[str(fb.offer_id)] = pax_by_offer_id.get(str(fb.offer_id), 0) + pax_cnt
            except Exception:
                pass

        # Fold every offer_id-keyed count into its shared flight_identity_key.
        identity_by_offer_id = FlightOfferCRUD.identity_keys_for_offer_ids(db, pax_by_offer_id.keys())
        for off_id, pax in pax_by_offer_id.items():
            booked_map[off_id] = booked_map.get(off_id, 0) + pax  # exact-offer_id lookup still works
            identity_key = identity_by_offer_id.get(off_id)
            if identity_key:
                booked_map[identity_key] = booked_map.get(identity_key, 0) + pax

        for tkey, pax in text_key_pax.items():
            booked_map[tkey] = booked_map.get(tkey, 0) + pax
    except Exception as exc:
        logger.warning("Could not fetch booked seats map: %s", exc)
    return booked_map


def _offers_to_cards(search_id: str, rows, pax_count: int, db=None) -> List[Dict[str, Any]]:
    rows = sorted(rows, key=lambda o: (o.total_amount is None, o.total_amount or 0.0))
    cards: List[Dict[str, Any]] = []
    seen: set = set()
    booked_map = _get_booked_seats_map(db) if db else {}

    for o in rows:
        provider = o.provider.value if hasattr(o.provider, "value") else str(o.provider)
        total = float(o.total_amount or 0.0)
        per_pax = round(total / max(1, pax_count), 2) if total else 0.0
        out_dep = _seg_at(o, 0, "departure_dt") or ""
        out_arr = _seg_at(o, 0, "arrival_dt") or ""
        ret_dep = _seg_at(o, 1, "departure_dt")
        ret_arr = _seg_at(o, 1, "arrival_dt")
        carrier = _seg_at(o, 0, "marketing_carrier") or o.marketing_carrier or "—"
        # Every leg's times, so multi-destination options that differ only on
        # leg 3+ aren't collapsed into one card.
        leg_times = tuple((s.get("departure_dt"), s.get("arrival_dt")) for s in _segs(o))
        key = (carrier, leg_times or (out_dep, out_arr, ret_dep), round(total, 2))
        if key in seen:
            continue
        seen.add(key)

        flight_num = _seg_at(o, 0, "flight_number") or carrier
        # Prefer the persisted column (real AvailableSeats from Aramix, set at search
        # time) over the segment-json copy, and only fall back to a conservative
        # default when Aramix genuinely didn't report a count.
        raw_avail = getattr(o, "available_seats", None)
        if raw_avail is None:
            raw_avail = _seg_at(o, 0, "available_seats")
        try:
            raw_avail_int = int(raw_avail) if raw_avail is not None else 9
        except (ValueError, TypeError):
            raw_avail_int = 9

        flight_key = f"{str(flight_num).strip().upper()}_{str(out_dep).strip()}" if flight_num and out_dep else None
        identity_key = getattr(o, "flight_identity_key", None)
        booked_seats = booked_map.get(identity_key, 0) if identity_key else 0
        if not booked_seats:
            booked_seats = booked_map.get(str(o.id), 0)
        if not booked_seats and flight_key:
            booked_seats = booked_map.get(flight_key, 0)

        remaining_seats = max(0, raw_avail_int - booked_seats)

        cards.append({
            "flight_ref": o.id,
            "offer_id": o.id,
            "search_id": search_id,
            "provider": provider,
            "airline": carrier,
            "flight_number": flight_num,
            "origin": _seg_at(o, 0, "origin"),
            "destination": _seg_at(o, 0, "destination"),
            "departure_time": out_dep,
            "arrival_time": out_arr,
            "return_departure_time": ret_dep,
            "return_arrival_time": ret_arr,
            "duration": _seg_at(o, 0, "duration") or "",
            "stops": _seg_at(o, 0, "stops") or 0,
            "cabin_class": _seg_at(o, 0, "cabin_class") or "Economy",
            "segments": _segs(o),
            "price_per_passenger": per_pax,
            "total_price": round(total, 2),
            "currency": o.currency or "EUR",
            "baggage_included": _bag_summary(o),
            "is_fare_families": bool(o.is_fare_families),
            "available_seats": remaining_seats,
            "booked_seats": booked_seats,
            "is_sold_out": remaining_seats <= 0,
            "ticket_issue_date_limit": (
                o.ticket_issue_date_limit.isoformat() if o.ticket_issue_date_limit else None
            ),
        })
        if len(cards) >= MAX_CARDS:
            break
    return cards


# Aramix booking-class / cabin codes -> the wizard's cabin buckets.
_CABIN_BUCKETS = {
    "PREMIUM_ECONOMY": {"W", "E", "A", "R", "PREMIUM", "PREMIUM_ECONOMY", "PREMIUM ECONOMY", "TURISTA PREMIUM"},
    "BUSINESS": {"C", "J", "D", "Z", "I", "BUSINESS", "BUS", "EJECUTIVA", "AFFAIRES"},
    "FIRST": {"F", "P", "FIRST", "FIRST_CLASS", "PRIMERA"},
}


def _cabin_bucket(card: Dict[str, Any]) -> str:
    """Same mapping as the wizard's normalizeCabinClass; low-cost fares count as economy."""
    if card.get("provider") == "lowcost":
        return "ECONOMY"
    code = str(card.get("cabin_class") or "").strip().upper()
    for bucket, codes in _CABIN_BUCKETS.items():
        if code in codes:
            return bucket
    return "ECONOMY"


async def search_servivuelo_flights(
    *,
    segments: List[Dict[str, Any]],
    pax: Dict[str, int],
    one_way: bool = False,
    direct_only: bool = False,
    low_cost: bool = True,
    multi_destination: bool = False,
    cabin_class: Optional[str] = None,
) -> Dict[str, Any]:
    """`segments`: [{origin, destination, departure_date}]  (a round-trip is 2
    segments; multi-destination is 2..6). `pax`: adults/children/infants plus
    optional *_residents; any "youth" count must already be folded into adults.
    `cabin_class` (ECONOMY / PREMIUM_ECONOMY / BUSINESS / FIRST) filters the
    results; when no fare matches, the other cabins come back as alternatives.
    """
    from ..integrations.aramix import AramixError, AramixUnavailable
    from ..schemas import FlightSearchRequest, FlightSegmentIn, FlightPaxIn
    from ..flights_service import FlightSearchService

    try:
        from backend.database import SessionLocal
    except Exception:  # pragma: no cover
        from ..db_config import SessionLocal  # type: ignore

    if not segments:
        return {"flights": [], "alternatives": [], "message": "No route specified.", "search_id": None}

    pax_count = max(1, int(pax.get("adults", 1)) + int(pax.get("children", 0)))

    def _build(seg_list, direct):
        return FlightSearchRequest(
            segments=[FlightSegmentIn(**s) for s in seg_list],
            pax=FlightPaxIn(
                adults=max(1, int(pax.get("adults", 1))),
                children=int(pax.get("children", 0)),
                infants=int(pax.get("infants", 0)),
                adult_residents=int(pax.get("adult_residents", 0)),
                child_residents=int(pax.get("child_residents", 0)),
                infant_residents=int(pax.get("infant_residents", 0)),
            ),
            include_lowcost=bool(low_cost),
            direct_only=bool(direct),
            multi_segment=bool(multi_destination) or len(seg_list) > 2,
        )

    try:
        seg_list = list(segments)
        if one_way:
            seg_list = seg_list[:1]

        db = SessionLocal()
        try:
            primary = FlightSearchService.search(db, _build(seg_list, direct_only))
            flights = _offers_to_cards(primary["search_id"], primary["offers"], pax_count, db)

            alternatives: List[Dict[str, Any]] = []
            message: Optional[str] = None
            search_id = primary["search_id"]

            if not flights and direct_only:
                alt = FlightSearchService.search(db, _build(seg_list, False))
                alternatives = _offers_to_cards(alt["search_id"], alt["offers"], pax_count, db)
                search_id = alt["search_id"]

            if cabin_class:
                other_cabins = [c for c in flights if _cabin_bucket(c) != cabin_class]
                flights = [c for c in flights if _cabin_bucket(c) == cabin_class]
                alternatives = [c for c in alternatives if _cabin_bucket(c) == cabin_class] or alternatives
                if not flights and other_cabins:
                    alternatives = other_cabins + alternatives

            if not flights and not alternatives:
                message = "No flights available for the selected route and dates."

            logger.info("[Servivuelo] %s flights, %s alternatives", len(flights), len(alternatives))
            return {"flights": flights, "alternatives": alternatives,
                    "message": message, "search_id": search_id}
        finally:
            db.close()

    except AramixUnavailable as exc:
        logger.warning("[Servivuelo] provider unavailable: %s", exc.message)
        return {"flights": [], "alternatives": [],
                "message": "Flight search is temporarily unavailable. Please try again shortly.",
                "search_id": None}
    except AramixError as exc:
        logger.warning("[Servivuelo] search error [%s] %s", exc.code, exc.message)
        return {"flights": [], "alternatives": [],
                "message": "No flights available for the selected criteria.",
                "search_id": None}
    except Exception as exc:  # never break the MOT flow on a flight-search bug
        logger.exception("[Servivuelo] unexpected search failure: %s", exc)
        return {"flights": [], "alternatives": [],
                "message": "Flight search failed unexpectedly.", "search_id": None}


def list_airports(query: str | None = None, limit: int = 20) -> List[Dict[str, Any]]:
    """Airport / city / station lookup for the From & To autocomplete."""
    from ..integrations.aramix import AramixError, AramixUnavailable
    from ..flights_service import FlightSearchService
    try:
        return FlightSearchService.airports(query, limit)
    except (AramixUnavailable, AramixError) as exc:
        logger.warning("[Servivuelo] airport list unavailable: %s", getattr(exc, "message", exc))
        return []

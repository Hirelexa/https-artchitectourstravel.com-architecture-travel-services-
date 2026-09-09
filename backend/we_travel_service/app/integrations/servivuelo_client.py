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


def _offers_to_cards(search_id: str, rows, pax_count: int) -> List[Dict[str, Any]]:
    rows = sorted(rows, key=lambda o: (o.total_amount is None, o.total_amount or 0.0))
    cards: List[Dict[str, Any]] = []
    seen: set = set()
    for o in rows:
        provider = o.provider.value if hasattr(o.provider, "value") else str(o.provider)
        total = float(o.total_amount or 0.0)
        per_pax = round(total / max(1, pax_count), 2) if total else 0.0
        out_dep = _seg_at(o, 0, "departure_dt") or ""
        out_arr = _seg_at(o, 0, "arrival_dt") or ""
        ret_dep = _seg_at(o, 1, "departure_dt")
        ret_arr = _seg_at(o, 1, "arrival_dt")
        carrier = _seg_at(o, 0, "marketing_carrier") or o.marketing_carrier or "—"
        key = (carrier, out_dep, out_arr, ret_dep, round(total, 2))
        if key in seen:
            continue
        seen.add(key)
        cards.append({
            "flight_ref": o.id,
            "offer_id": o.id,
            "search_id": search_id,
            "provider": provider,
            "airline": carrier,
            "flight_number": _seg_at(o, 0, "flight_number") or carrier,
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
            "ticket_issue_date_limit": (
                o.ticket_issue_date_limit.isoformat() if o.ticket_issue_date_limit else None
            ),
        })
        if len(cards) >= MAX_CARDS:
            break
    return cards


async def search_servivuelo_flights(
    *,
    segments: List[Dict[str, Any]],
    pax: Dict[str, int],
    one_way: bool = False,
    direct_only: bool = False,
    low_cost: bool = True,
    multi_destination: bool = False,
) -> Dict[str, Any]:
    """`segments`: [{origin, destination, departure_date}]  (a round-trip is 2
    segments; multi-destination is 2..6). `pax`: adults/children/infants plus
    optional *_residents; any "youth" count must already be folded into adults.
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
            flights = _offers_to_cards(primary["search_id"], primary["offers"], pax_count)

            alternatives: List[Dict[str, Any]] = []
            message: Optional[str] = None
            search_id = primary["search_id"]

            if not flights and direct_only:
                alt = FlightSearchService.search(db, _build(seg_list, False))
                alternatives = _offers_to_cards(alt["search_id"], alt["offers"], pax_count)
                search_id = alt["search_id"]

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

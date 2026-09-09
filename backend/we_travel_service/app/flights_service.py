"""Business logic for the Aramix flight integration: the booking state machine,
provider branching, the W001_DIFFEMB price handshake, and realtime events.

Every mutation follows the repo convention: mutate -> db.commit() ->
enqueue_and_broadcast(...). Provider errors raise AramixError; transport/config
failures raise AramixUnavailable so callers (e.g. MOT search) can degrade.
"""
import json
import logging

from sqlalchemy.orm import Session

from . import models
from .config import settings
from .flights_crud import (
    FlightSearchCRUD, FlightOfferCRUD, FlightBookingCRUD, FlightTravelerCRUD,
    FlightSegmentCRUD, FlightBookingEventCRUD,
)
from .integrations.aramix import (
    client as aramix, mappers, AramixError, AramixUnavailable,
    collect_warnings, price_diff_warning, INCLUDE_NDC_NONE,
)

logger = logging.getLogger(__name__)
S = models.FlightBookingStateEnum

try:  # realtime mesh is optional in some run configs
    from .realtime.publisher import enqueue_and_broadcast
except Exception:  # pragma: no cover
    def enqueue_and_broadcast(*_a, **_kw):  # type: ignore
        return None


# ══════════════════════════════════════════════════════════════════════
_AIRPORTS_CACHE: dict = {"rows": None, "ts": 0.0}
_AIRPORTS_TTL = 6 * 3600


class FlightSearchService:
    @staticmethod
    def search(db: Session, req, *, user_id: str | None = None) -> dict:
        """Runs AirAvailSearch / AirAvailMultiSegmentSearch, persists the search +
        every offer, returns rows. Raises AramixUnavailable if the provider is
        unreachable/unconfigured."""
        pax = {
            "adults": req.pax.adults, "children": req.pax.children, "infants": req.pax.infants,
            "adult_residents": getattr(req.pax, "adult_residents", 0),
            "child_residents": getattr(req.pax, "child_residents", 0),
            "infant_residents": getattr(req.pax, "infant_residents", 0),
        }
        segments = [{"origin": s.origin, "destination": s.destination,
                     "departure_date": s.departure_date} for s in req.segments]
        multi = bool(getattr(req, "multi_segment", False)) or len(segments) > 2
        search_type = ("MULTI" if multi else
                       "RETURN" if len(segments) == 2 else "ONEWAY")

        rq = mappers.build_avail_rq(
            segments, pax, req.include_lowcost, req.include_ndc or INCLUDE_NDC_NONE,
            direct_only=bool(getattr(req, "direct_only", False)),
        )
        rs = (aramix.air_avail_multi_segment_search(rq) if multi
              else aramix.air_avail_search(rq))                # AramixError on .Error
        offers = mappers.avail_rs_to_offers(rs)
        request_id = (offers[0]["request_id"] if offers
                      else getattr(rs, "RequestID", None))

        search = FlightSearchCRUD.create(
            db, request_id=request_id, search_type=search_type,
            origin=segments[0]["origin"], destination=segments[0]["destination"],
            segments=segments, pax=pax, include_lowcost=req.include_lowcost,
            include_ndc=req.include_ndc, trip_id=getattr(req, "trip_id", None),
            created_by=user_id,
        )
        rows = FlightOfferCRUD.bulk_create(db, search.id, offers)
        FlightBookingEventCRUD.log(db, method="AirAvailSearch", request_id=request_id)
        db.commit()
        return {"search_id": search.id, "request_id": search.request_id, "offers": rows}

    @staticmethod
    def list_offers(db: Session, search_id: str):
        return FlightOfferCRUD.list_for_search(db, search_id)

    @staticmethod
    def airports(query: str | None = None, limit: int = 20) -> list[dict]:
        """AirDestinationAirportsList (cached ~6h). Filter by IATA / name substring."""
        import time
        now = time.time()
        if _AIRPORTS_CACHE["rows"] is None or now - _AIRPORTS_CACHE["ts"] > _AIRPORTS_TTL:
            rs = aramix.air_destination_airports_list()
            _AIRPORTS_CACHE["rows"] = mappers.airports_rs_to_list(rs)
            _AIRPORTS_CACHE["ts"] = now
        rows = _AIRPORTS_CACHE["rows"] or []
        q = (query or "").strip().lower()
        if not q:
            return rows[:limit]
        exact = [r for r in rows if r["iata"].lower() == q]
        starts = [r for r in rows if r["iata"].lower().startswith(q) or (r["name"] or "").lower().startswith(q)]
        contains = [r for r in rows if q in (r["name"] or "").lower() or q in r["iata"].lower()]
        seen, out = set(), []
        for r in exact + starts + contains:
            if r["iata"] in seen:
                continue
            seen.add(r["iata"])
            out.append(r)
            if len(out) >= limit:
                break
        return out


# ══════════════════════════════════════════════════════════════════════
class FlightBookingService:

    # ── CREATE (Amadeus / NDC pre-check / LowCost pre-check+check-fee) ──
    @staticmethod
    def create(db: Session, req, *, user_id: str | None = None) -> models.FlightBooking:
        offer = FlightOfferCRUD.get(db, req.offer_id)
        if offer is None:
            raise AramixError("NO_OFFER", "Unknown offer_id (search may have expired)")

        provider = offer.provider.value if hasattr(offer.provider, "value") else str(offer.provider)
        payment_form = req.payment_form or settings.ARAMIX_PAYMENT_FORM
        travelers = [t.model_dump() for t in req.travelers]

        booking = FlightBookingCRUD.create_from_offer(
            db, offer, provider=provider, payment_form=payment_form, created_by=user_id,
            trip_id=req.trip_id, we_travel_booking_id=req.we_travel_booking_id,
            mot_booking_id=req.mot_booking_id,
        )
        db.commit()

        offer_dict = FlightOfferCRUD.to_offer_dict(offer)
        precheck_ndc_id = luggage_request_id = None

        try:
            if provider == "ndc":
                pre = aramix.air_booking_precheck_ndc(_precheck_rq(offer_dict))
                precheck_ndc_id = getattr(pre, "RequestID", None)
                FlightBookingCRUD.set_state(db, booking, booking.state, precheck_id=precheck_ndc_id)
                FlightBookingEventCRUD.log(db, method="AirBookingPreCheckNDC",
                                           flight_booking_id=booking.id, request_id=precheck_ndc_id)

            elif provider == "lowcost":
                pre = aramix.air_booking_precheck_lowcost_tf(_precheck_rq(offer_dict))
                luggage_request_id = (getattr(pre, "RequestID", None)
                                      or getattr(pre, "LuggageRequestID", None))
                fee_rq = mappers.build_air_booking_rq(
                    offer_dict, travelers, payment_form=payment_form,
                    luggage_request_id=luggage_request_id,
                )
                aramix.air_booking_check_fee_lowcost_tf(fee_rq)
                FlightBookingCRUD.set_state(db, booking, booking.state,
                                            luggage_request_id=luggage_request_id,
                                            precheck_id=luggage_request_id)
                FlightBookingEventCRUD.log(db, method="AirBookingCheckFeeLowCostTf",
                                           flight_booking_id=booking.id, request_id=luggage_request_id)

            create_rq = mappers.build_air_booking_rq(
                offer_dict, travelers, payment_form=payment_form,
                precheck_ndc_id=precheck_ndc_id, luggage_request_id=luggage_request_id,
                fare_families_request_id=(offer.request_id if req.fare_families_description else None),
                fare_families_description=req.fare_families_description,
                residents=any(t.get("is_resident") for t in travelers),
            )
            rs = aramix.air_booking_create(create_rq)
            data = mappers.booking_rs_to_dict(rs)
            warnings = collect_warnings(rs)

            FlightBookingCRUD.apply_booking_dict(db, booking, data)
            FlightTravelerCRUD.replace(db, booking.id, data.get("travelers") or travelers)
            FlightSegmentCRUD.replace(db, booking.id, data.get("segments") or [])

            issued = _issued(data)
            FlightBookingCRUD.set_state(db, booking, S.TICKETED if issued else S.CREATED)
            if req.fare_families_description:
                booking.fare_families_request_id = offer.request_id
                booking.fare_families_description_json = json.dumps(req.fare_families_description)
            FlightBookingEventCRUD.log(db, method="AirBookingCreate", flight_booking_id=booking.id,
                                       request_id=data.get("request_id"), warnings=warnings)
            db.commit()
        except AramixError as e:
            FlightBookingCRUD.set_error(db, booking, e.code, e.message)
            FlightBookingEventCRUD.log(db, method="AirBookingCreate", flight_booking_id=booking.id,
                                       ok=False, error_code=e.code, error_message=e.message)
            db.commit()
            _broadcast(db, booking, "failed")
            raise

        _broadcast(db, booking, "ticketed" if booking.state == S.TICKETED else "created")
        return booking

    # ── MARK TO TICKETING (Amadeus; W001_DIFFEMB two-step) ─────────────
    @staticmethod
    def mark_to_ticketing(db: Session, booking_id: str,
                          accept_amount_difference: float | None = None) -> models.FlightBooking:
        booking = _require(db, booking_id)
        rq = mappers.build_mark_to_ticketing_rq(
            booking.aramix_booking_id, booking.payment_form or settings.ARAMIX_PAYMENT_FORM,
            amount_difference=accept_amount_difference,           # step 2 of the handshake
        )
        rs = aramix.air_booking_mark_to_ticketing(rq)
        warnings = collect_warnings(rs)
        data = mappers.booking_rs_to_dict(rs)

        if price_diff_warning(warnings) and accept_amount_difference is None:
            delta = data.get("amount_difference")
            FlightBookingCRUD.set_state(db, booking, S.PRICE_CHANGED, amount_difference=delta)
            FlightBookingEventCRUD.log(db, method="AirBookingMarkToTicketing",
                                       flight_booking_id=booking.id, warnings=warnings)
            db.commit()
            _broadcast(db, booking, "price_changed")
            if delta and 0 < float(delta) <= settings.ARAMIX_MAX_PRICE_DIFF:
                return FlightBookingService.mark_to_ticketing(db, booking_id,
                                                              accept_amount_difference=float(delta))
            return booking

        FlightBookingCRUD.apply_booking_dict(db, booking, data)
        if data.get("travelers"):
            FlightTravelerCRUD.replace(db, booking.id, data["travelers"])
        issued = _issued(data)
        FlightBookingCRUD.set_state(db, booking, S.TICKETED if issued else S.MARKED_TO_TICKETING)
        FlightBookingEventCRUD.log(db, method="AirBookingMarkToTicketing",
                                   flight_booking_id=booking.id, warnings=warnings)
        db.commit()
        _broadcast(db, booking, "ticketed" if issued else "marked_to_ticketing")
        return booking

    # ── TICKETING (NDC deferred / LowCost) ────────────────────────────
    @staticmethod
    def ticketing(db: Session, booking_id: str) -> models.FlightBooking:
        booking = _require(db, booking_id)
        provider = booking.provider.value if hasattr(booking.provider, "value") else str(booking.provider)

        if provider == "lowcost":
            rs = aramix.air_booking_ticketing_lowcost_tf(
                {"LowCostPreReserveID": booking.precheck_id})
            status = (getattr(rs, "BookingStatusTravelfusion", None) or "").strip()
            tf, state = {
                "Succeeded": ("LCE", S.TICKETED),
                "Failed": ("LCC", S.CANCELLED),
                "Unconfirmed": ("LCP", S.PENDING),
            }.get(status, ("LCP", S.PENDING))
            data = mappers.booking_rs_to_dict(rs)
            FlightBookingCRUD.apply_booking_dict(db, booking, data)
            if data.get("travelers"):
                FlightTravelerCRUD.replace(db, booking.id, data["travelers"])
            FlightBookingCRUD.set_state(db, booking, state, travelfusion_status=tf)
            FlightBookingEventCRUD.log(db, method="AirBookingTicketingLowCostTf",
                                       flight_booking_id=booking.id)
            db.commit()
            _broadcast(db, booking, {"LCE": "ticketed", "LCC": "failed", "LCP": "pending"}[tf])
            return booking

        rs = aramix.air_booking_ticketing({"BookingID": int(booking.aramix_booking_id),
                                           "PaymentForm": booking.payment_form or settings.ARAMIX_PAYMENT_FORM})
        data = mappers.booking_rs_to_dict(rs)
        FlightBookingCRUD.apply_booking_dict(db, booking, data)
        if data.get("travelers"):
            FlightTravelerCRUD.replace(db, booking.id, data["travelers"])
        FlightBookingCRUD.set_state(db, booking, S.TICKETED)
        FlightBookingEventCRUD.log(db, method="AirBookingTicketing", flight_booking_id=booking.id)
        db.commit()
        _broadcast(db, booking, "ticketed")
        return booking

    # ── UPDATE PRICE (Amadeus 2-call handshake) ───────────────────────
    @staticmethod
    def update_price(db: Session, booking_id: str, *, accept: bool = False,
                     agency_net_amount: float | None = None) -> models.FlightBooking:
        booking = _require(db, booking_id)
        rq = {"BookingID": int(booking.aramix_booking_id)}
        if accept:
            rq["AmountDifferenceAccepted"] = booking.amount_difference
            rq["AgencyNetAmount"] = agency_net_amount
        rs = aramix.air_booking_update_price(rq)
        diff = getattr(rs, "AmountDifference", None) or getattr(rs, "DiferencialRealExistente", None)
        data = mappers.booking_rs_to_dict(rs)
        if diff and not accept:
            FlightBookingCRUD.set_state(db, booking, S.PRICE_CHANGED, amount_difference=float(diff))
        else:
            FlightBookingCRUD.apply_booking_dict(db, booking, data)
        FlightBookingEventCRUD.log(db, method="AirBookingUpdatePrice", flight_booking_id=booking.id)
        db.commit()
        _broadcast(db, booking, "price_updated")
        return booking

    # ── CANCEL ───────────────────────────────────────────────────────
    @staticmethod
    def cancel(db: Session, booking_id: str) -> models.FlightBooking:
        booking = _require(db, booking_id)
        if booking.state == S.TICKETED:
            raise AramixError("TICKETED", "Booking is ticketed — use cancel-tickets instead")
        provider = booking.provider.value if hasattr(booking.provider, "value") else str(booking.provider)
        if provider == "lowcost":
            raise AramixError("NOT_SUPPORTED", "Servivuelo does not implement LowCost cancellation")
        aramix.air_booking_cancel(booking.aramix_booking_id)
        FlightBookingCRUD.set_state(db, booking, S.CANCELLED)
        FlightBookingEventCRUD.log(db, method="AirBookingCancel", flight_booking_id=booking.id)
        db.commit()
        _broadcast(db, booking, "cancelled")
        return booking

    @staticmethod
    def cancel_tickets(db: Session, booking_id: str) -> models.FlightBooking:
        booking = _require(db, booking_id)
        aramix.air_booking_cancel_tickets(booking.aramix_booking_id)
        FlightBookingCRUD.set_state(db, booking, S.TICKETS_CANCELLED)
        FlightBookingEventCRUD.log(db, method="AirBookingCancelTickets", flight_booking_id=booking.id)
        db.commit()
        _broadcast(db, booking, "tickets_cancelled")
        return booking

    @staticmethod
    def get(db: Session, booking_id: str):
        return FlightBookingCRUD.get(db, booking_id)


# ── helpers ──────────────────────────────────────────────────────────
def _require(db, booking_id) -> models.FlightBooking:
    b = FlightBookingCRUD.get(db, booking_id)
    if b is None:
        raise AramixError("NO_BOOKING", "Unknown flight booking id")
    if not b.aramix_booking_id and b.state in (S.DRAFT, S.FAILED):
        raise AramixError("NO_PNR", "Flight booking was never created at the provider")
    return b


def _issued(data: dict) -> bool:
    if data.get("has_tickets"):
        return True
    return any(t.get("ticket_number") for t in (data.get("travelers") or []))


def _precheck_rq(offer_dict: dict) -> dict:
    return {
        "RequestID": offer_dict["request_id"],
        "PricingGroupID": offer_dict["pricing_group_id"],
        "PricingGroupOptionID": offer_dict["pricing_group_option_id"],
        "ItineraryIDs": offer_dict["itinerary_ids"],
    }


def _broadcast(db, booking: models.FlightBooking, action: str):
    try:
        enqueue_and_broadcast(db, f"flight.booking.{action}", {
            "id": booking.id,
            "state": booking.state.value if hasattr(booking.state, "value") else booking.state,
            "provider": booking.provider.value if hasattr(booking.provider, "value") else booking.provider,
            "booking_reference": booking.booking_reference,
            "aramix_booking_id": booking.aramix_booking_id,
            "amount_total": booking.amount_total,
            "amount_difference": booking.amount_difference,
            "travelfusion_status": booking.travelfusion_status,
            "trip_id": booking.trip_id,
            "mot_booking_id": booking.mot_booking_id,
        })
    except Exception as exc:  # never let realtime break a booking flow
        logger.warning("flight realtime broadcast failed: %s", exc)

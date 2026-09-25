"""Persistence for the Aramix flight integration. Pure DB work — no SOAP here.
Mirrors the static-method style of `crud.py`."""
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session

from . import models

S = models.FlightBookingStateEnum


def _dumps(v):
    return json.dumps(v, default=str) if v is not None else None


def _loads(v, fallback):
    try:
        return json.loads(v) if v else fallback
    except Exception:
        return fallback


def _int_or_none(v):
    try:
        return int(v) if v is not None else None
    except (ValueError, TypeError):
        return None


def _flight_identity_key(o: dict) -> str | None:
    """Stable identity of the physical flight+fare this offer represents,
    independent of the ephemeral per-search FlightOffer row. Built from each
    itinerary segment's carrier/flight-number/departure-time plus the fare
    type, so two independent searches for the same real flight collapse to
    the same key even though each gets its own `FlightOffer.id`."""
    segs = o.get("segments") or []
    parts = []
    for s in segs:
        carrier = str(s.get("marketing_carrier") or "").strip().upper()
        flight_no = str(s.get("flight_number") or "").strip().upper()
        dep = str(s.get("departure_dt") or "").strip()
        if not (carrier or flight_no) or not dep:
            continue
        parts.append(f"{carrier}{flight_no}@{dep}")
    if not parts:
        return None
    fare = str(o.get("fare_type") or "").strip().upper()
    return "|".join(parts) + (f"::{fare}" if fare else "")


class FlightSearchCRUD:
    @staticmethod
    def create(db: Session, *, request_id, search_type, origin, destination, segments,
               pax, include_lowcost, include_ndc, trip_id=None, created_by=None,
               ttl_minutes: int = 20) -> models.FlightSearch:
        row = models.FlightSearch(
            request_id=request_id, search_type=search_type, origin=origin,
            destination=destination, segments_json=_dumps(segments), pax_json=_dumps(pax),
            include_lowcost=include_lowcost, include_ndc=include_ndc,
            trip_id=trip_id, created_by=created_by,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes),
        )
        db.add(row)
        db.flush()
        return row

    @staticmethod
    def get(db: Session, search_id: str):
        return db.query(models.FlightSearch).filter(models.FlightSearch.id == search_id).first()


class FlightOfferCRUD:
    @staticmethod
    def bulk_create(db: Session, search_id: str, offers: list[dict]) -> list[models.FlightOffer]:
        rows = []
        for o in offers:
            row = models.FlightOffer(
                search_id=search_id,
                request_id=o.get("request_id"),
                pricing_group_id=o.get("pricing_group_id"),
                pricing_group_option_id=o.get("pricing_group_option_id"),
                itinerary_ids_json=_dumps(o.get("itinerary_ids")),
                marketing_carrier=o.get("marketing_carrier"),
                provider=o.get("provider", "amadeus"),
                fare_type=o.get("fare_type"),
                is_fare_families=bool(o.get("is_fare_families")),
                is_resident_destination=bool(o.get("is_resident_destination")),
                mandatory_tsa=bool(o.get("mandatory_tsa")),
                transit_usa=bool(o.get("transit_usa")),
                total_amount=o.get("total_amount"),
                total_agency_amount=o.get("total_agency_amount"),
                currency=o.get("currency", "EUR"),
                taxes_json=_dumps(o.get("taxes")),
                baggage_json=_dumps(o.get("baggage")),
                segments_json=_dumps(o.get("segments")),
                available_seats=_int_or_none(o.get("available_seats")),
                flight_identity_key=_flight_identity_key(o),
                ticket_issue_date_limit=_parse_dt(o.get("ticket_issue_date_limit")),
            )
            db.add(row)
            rows.append(row)
        db.flush()
        return rows

    @staticmethod
    def get(db: Session, offer_id: str):
        return db.query(models.FlightOffer).filter(models.FlightOffer.id == offer_id).first()

    @staticmethod
    def lock_for_booking(db: Session, offer_id: str):
        """SELECT ... FOR UPDATE the offer row. Guards against a duplicate
        resubmit of the exact same offer_id, but NOT against two different
        offer rows that represent the same physical flight (every search
        mints new rows) — use `acquire_flight_lock` for that."""
        return (db.query(models.FlightOffer)
                  .filter(models.FlightOffer.id == offer_id)
                  .with_for_update()
                  .first())

    @staticmethod
    def acquire_flight_lock(db: Session, identity_key: str) -> None:
        """Transaction-scoped Postgres advisory lock keyed by the physical
        flight's identity (`flight_identity_key`), not by any one offer row.
        Blocks any other transaction booking the SAME real flight+fare — even
        one from a completely different search with a different offer_id —
        until this transaction commits or rolls back. Self-releasing; no
        cleanup needed. Must be called before reading the seat-capacity
        aggregate so the read-then-decide is effectively atomic."""
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": identity_key})

    @staticmethod
    def identity_keys_for_offer_ids(db: Session, offer_ids) -> dict:
        """Bulk-resolve offer_id -> flight_identity_key, so callers aggregating
        booked seats across many bookings can fold bookings against different
        offer rows for the same physical flight into one count."""
        ids = [str(i) for i in offer_ids if i]
        if not ids:
            return {}
        rows = (db.query(models.FlightOffer.id, models.FlightOffer.flight_identity_key)
                  .filter(models.FlightOffer.id.in_(ids))
                  .all())
        return {str(oid): key for oid, key in rows}

    @staticmethod
    def list_for_search(db: Session, search_id: str):
        return (db.query(models.FlightOffer)
                  .filter(models.FlightOffer.search_id == search_id)
                  .order_by(models.FlightOffer.total_amount.asc().nullslast())
                  .all())

    @staticmethod
    def to_offer_dict(o: models.FlightOffer) -> dict:
        return {
            "request_id": o.request_id,
            "pricing_group_id": o.pricing_group_id,
            "pricing_group_option_id": o.pricing_group_option_id,
            "itinerary_ids": _loads(o.itinerary_ids_json, []),
            "marketing_carrier": o.marketing_carrier,
            "currency": o.currency,
            "provider": o.provider.value if hasattr(o.provider, "value") else o.provider,
        }


class FlightBookingCRUD:
    @staticmethod
    def create_from_offer(db: Session, offer: models.FlightOffer, *, provider, payment_form,
                          created_by=None, **links) -> models.FlightBooking:
        row = models.FlightBooking(
            offer_id=offer.id, search_id=offer.search_id, provider=provider,
            state=S.DRAFT, payment_form=payment_form, currency=offer.currency,
            amount_total=offer.total_amount, amount_agency=offer.total_agency_amount,
            ticket_issue_date_limit=offer.ticket_issue_date_limit,
            is_resident=bool(offer.is_resident_destination),
            created_by=created_by,
            trip_id=links.get("trip_id"),
            we_travel_booking_id=links.get("we_travel_booking_id"),
            mot_booking_id=links.get("mot_booking_id"),
        )
        db.add(row)
        db.flush()
        return row

    @staticmethod
    def get(db: Session, booking_id: str):
        return db.query(models.FlightBooking).filter(models.FlightBooking.id == booking_id).first()

    @staticmethod
    def list(db: Session, *, mot_booking_id=None, trip_id=None, limit=100):
        q = db.query(models.FlightBooking)
        if mot_booking_id:
            q = q.filter(models.FlightBooking.mot_booking_id == mot_booking_id)
        if trip_id:
            q = q.filter(models.FlightBooking.trip_id == trip_id)
        return q.order_by(models.FlightBooking.created_at.desc()).limit(limit).all()

    @staticmethod
    def apply_booking_dict(db: Session, booking: models.FlightBooking, data: dict):
        if data.get("aramix_booking_id"):
            booking.aramix_booking_id = data["aramix_booking_id"]
        if data.get("booking_reference"):
            booking.booking_reference = data["booking_reference"]
        if data.get("amount_total") is not None:
            booking.amount_total = data["amount_total"]
        if data.get("amount_agency") is not None:
            booking.amount_agency = data["amount_agency"]
        if data.get("currency"):
            booking.currency = data["currency"]
        if data.get("amount_difference") is not None:
            booking.amount_difference = data["amount_difference"]
        if data.get("ticket_issue_date_limit"):
            booking.ticket_issue_date_limit = _parse_dt(data["ticket_issue_date_limit"])
        if data.get("travelfusion_status"):
            booking.travelfusion_status = data["travelfusion_status"]
        db.flush()

    @staticmethod
    def set_state(db: Session, booking: models.FlightBooking, state, **extra):
        booking.state = state
        for k, v in extra.items():
            setattr(booking, k, v)
        db.flush()

    @staticmethod
    def set_error(db: Session, booking: models.FlightBooking, code, message):
        booking.state = S.FAILED
        booking.last_error_code = (code or "")[:24]
        booking.last_error_message = message
        db.flush()


class FlightTravelerCRUD:
    _FIELDS = (
        "traveler_id", "type", "title", "first_name", "last_name", "document_type",
        "document_number", "birth_date", "email", "phone", "is_resident",
        "resident_document_type", "resident_city_code", "ticket_number",
        "ticket_amount", "tax_amount", "fee_amount",
    )

    @classmethod
    def replace(cls, db: Session, booking_id: str, travelers: list[dict]):
        (db.query(models.FlightTraveler)
           .filter(models.FlightTraveler.flight_booking_id == booking_id)
           .delete(synchronize_session=False))
        for t in travelers or []:
            db.add(models.FlightTraveler(
                flight_booking_id=booking_id,
                baggage_selection_json=_dumps(t.get("baggage_selection")),
                **{k: t.get(k) for k in cls._FIELDS},
            ))
        db.flush()


class FlightSegmentCRUD:
    _FIELDS = (
        "segment_number", "origin", "destination", "departure_dt", "arrival_dt",
        "marketing_carrier", "operating_carrier", "flight_number",
        "cabin_class", "cabin_type", "fare_code",
    )

    @classmethod
    def replace(cls, db: Session, booking_id: str, segments: list[dict]):
        (db.query(models.FlightSegment)
           .filter(models.FlightSegment.flight_booking_id == booking_id)
           .delete(synchronize_session=False))
        for s in segments or []:
            row = {k: s.get(k) for k in cls._FIELDS}
            row["departure_dt"] = _parse_dt(row.get("departure_dt"))
            row["arrival_dt"] = _parse_dt(row.get("arrival_dt"))
            db.add(models.FlightSegment(
                flight_booking_id=booking_id, legs_json=_dumps(s.get("legs")), **row,
            ))
        db.flush()


class FlightBookingEventCRUD:
    @staticmethod
    def log(db: Session, *, method, flight_booking_id=None, request_id=None, ok=True,
            warnings=None, error_code=None, error_message=None):
        db.add(models.FlightBookingEvent(
            method=method, flight_booking_id=flight_booking_id, request_id=request_id,
            ok=ok,
            warnings_json=_dumps([{"code": w.code, "message": w.message} for w in (warnings or [])]),
            error_code=(error_code or None) and str(error_code)[:24],
            error_message=error_message,
        ))
        db.flush()


def _parse_dt(v):
    if v is None or isinstance(v, datetime):
        return v
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except Exception:
        return None

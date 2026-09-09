"""Flights (Aramix / Servivuelo) — operations API.

Search + full booking lifecycle. Credentials never leave the server; this router
only ever returns the clean application model. Mounted at /we-travel/api/v1/flights.

Auth note: this ops surface is admin-only (`require_admin`). The public MOT
wizard never calls it directly — it uses the unauthenticated
`/mot/public/flights/search` proxy in `mot.py`.
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..db_config import get_db
from ..middleware.auth import require_admin
from .. import schemas
from ..config import settings
from ..flights_service import FlightSearchService, FlightBookingService
from ..flights_crud import FlightBookingCRUD
from ..integrations.aramix import AramixError, AramixUnavailable, is_configured

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/flights", tags=["Flights (Aramix)"],
                   dependencies=[Depends(require_admin)])


def _guard(fn):
    try:
        return fn()
    except AramixUnavailable as e:
        raise HTTPException(status_code=503, detail={"code": e.code, "message": e.message})
    except AramixError as e:
        raise HTTPException(status_code=502, detail={"code": e.code, "message": e.message})


@router.get("/status")
def status():
    """Lightweight readiness probe — does NOT expose any credential value."""
    return {
        "enabled": bool(settings.ARAMIX_ENABLED),
        "env": settings.ARAMIX_ENV,
        "configured": is_configured(),
        "service_url": settings.ARAMIX_SERVICE_URL,
        "payment_form": settings.ARAMIX_PAYMENT_FORM,
    }


@router.post("/search", response_model=schemas.FlightSearchResponse)
def search(body: schemas.FlightSearchRequest, db: Session = Depends(get_db)):
    result = _guard(lambda: FlightSearchService.search(db, body))
    return schemas.FlightSearchResponse(
        search_id=result["search_id"],
        request_id=result["request_id"],
        provider_available=True,
        offers=result["offers"],
    )


@router.get("/searches/{search_id}/offers", response_model=list[schemas.FlightOfferOut])
def list_offers(search_id: str, db: Session = Depends(get_db)):
    return FlightSearchService.list_offers(db, search_id)


@router.post("/bookings", response_model=schemas.FlightBookingOut)
def create_booking(body: schemas.FlightBookingCreateRequest, db: Session = Depends(get_db)):
    return _guard(lambda: FlightBookingService.create(db, body))


@router.post("/bookings/{booking_id}/mark-to-ticketing", response_model=schemas.FlightBookingOut)
def mark_to_ticketing(booking_id: str, body: schemas.MarkToTicketingRequest,
                      db: Session = Depends(get_db)):
    return _guard(lambda: FlightBookingService.mark_to_ticketing(
        db, booking_id, body.accept_amount_difference))


@router.post("/bookings/{booking_id}/ticketing", response_model=schemas.FlightBookingOut)
def ticketing(booking_id: str, db: Session = Depends(get_db)):
    return _guard(lambda: FlightBookingService.ticketing(db, booking_id))


@router.post("/bookings/{booking_id}/update-price", response_model=schemas.FlightBookingOut)
def update_price(booking_id: str, body: schemas.UpdatePriceRequest, db: Session = Depends(get_db)):
    return _guard(lambda: FlightBookingService.update_price(
        db, booking_id, accept=body.accept, agency_net_amount=body.agency_net_amount))


@router.post("/bookings/{booking_id}/cancel", response_model=schemas.FlightBookingOut)
def cancel(booking_id: str, db: Session = Depends(get_db)):
    return _guard(lambda: FlightBookingService.cancel(db, booking_id))


@router.post("/bookings/{booking_id}/cancel-tickets", response_model=schemas.FlightBookingOut)
def cancel_tickets(booking_id: str, db: Session = Depends(get_db)):
    return _guard(lambda: FlightBookingService.cancel_tickets(db, booking_id))


@router.get("/bookings/{booking_id}", response_model=schemas.FlightBookingOut)
def get_booking(booking_id: str, db: Session = Depends(get_db)):
    b = FlightBookingCRUD.get(db, booking_id)
    if not b:
        raise HTTPException(404, "Flight booking not found")
    return b


@router.get("/bookings", response_model=list[schemas.FlightBookingOut])
def list_bookings(mot_booking_id: str | None = Query(None), trip_id: str | None = Query(None),
                  db: Session = Depends(get_db)):
    return FlightBookingCRUD.list(db, mot_booking_id=mot_booking_id, trip_id=trip_id)

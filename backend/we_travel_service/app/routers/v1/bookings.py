from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from ...db_config import get_db
from ... import schemas
from ...crud import BookingCRUD, InvoiceCRUD, _participant_to_response
from ...services import BookingService
from ...middleware.auth import get_current_user, is_staff_user
from ...models import User, UserRole
from ...realtime.publisher import enqueue_and_broadcast

router = APIRouter()

# cf261126 integration: "see / manage every booking" is for any Admin Portal
# user (Master or Staff User), not only role admin. The router is mounted with
# staff_for_admin_api, so customers never reach these routes with a token.


def _booking_event_payload(booking) -> dict:
    return {
        "id": booking.id,
        "tour_id": booking.tour_id,
        "customer_id": booking.customer_id,
        "status": booking.status.value if booking.status else None,
        "total_price": booking.total_price,
        "balance_due": booking.balance_due,
    }


@router.post("", response_model=schemas.BookingResponse, status_code=201)
def create_booking(
    data: schemas.BookingCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = BookingService.create_booking(db, data, customer_id=current_user.id)
    enqueue_and_broadcast(db, "booking.created", _booking_event_payload(booking))
    return booking


@router.get("", response_model=List[schemas.BookingResponse])
def list_bookings(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if is_staff_user(current_user):
        return BookingCRUD.get_all(db, skip=skip, limit=limit)
    return BookingCRUD.get_by_customer(db, current_user.id)


@router.get("/{booking_id}", response_model=schemas.BookingResponse)
def get_booking(
    booking_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = BookingCRUD.get_by_id(db, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if not is_staff_user(current_user) and booking.customer_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    return booking


@router.put("/{booking_id}/status", response_model=schemas.BookingResponse)
def update_booking_status(
    booking_id: str,
    data: schemas.BookingStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not is_staff_user(current_user):
        raise HTTPException(status_code=403, detail="Admin access required")
    booking = BookingCRUD.get_by_id(db, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    booking = BookingCRUD.update_status(db, booking, data.status)
    enqueue_and_broadcast(db, "booking.updated", _booking_event_payload(booking))
    return booking


@router.delete("/{booking_id}", status_code=204)
def cancel_booking(
    booking_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = BookingCRUD.get_by_id(db, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if not is_staff_user(current_user) and booking.customer_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    BookingService.cancel_booking(db, booking_id)
    enqueue_and_broadcast(db, "booking.updated", {"id": booking_id, "status": "cancelled"})


@router.post("/{booking_id}/participants", response_model=schemas.BookingParticipantResponse, status_code=201)
def add_participant(
    booking_id: str,
    data: schemas.BookingParticipantCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = BookingCRUD.get_by_id(db, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if not is_staff_user(current_user) and booking.customer_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    participant = BookingCRUD.add_participant(db, booking_id, data.model_dump())
    return _participant_to_response(participant, booking)


@router.get("/{booking_id}/participants", response_model=List[schemas.BookingParticipantResponse])
def list_participants(
    booking_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = BookingCRUD.get_by_id(db, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if not is_staff_user(current_user) and booking.customer_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    participants = BookingCRUD.get_participants(db, booking_id)
    return [_participant_to_response(p, booking) for p in participants]


@router.get("/{booking_id}/invoice", response_model=schemas.InvoiceResponse)
def get_invoice(
    booking_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = BookingCRUD.get_by_id(db, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if not is_staff_user(current_user) and booking.customer_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    invoice = InvoiceCRUD.get_by_booking(db, booking_id)
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice


@router.post("/run-reminders")
def trigger_scheduled_reminders(
    target_days: int = 7,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not is_staff_user(current_user):
        raise HTTPException(status_code=403, detail="Admin only")
    from ...services import EmailService
    return EmailService.run_all_scheduled_reminders(db, target_days=target_days)


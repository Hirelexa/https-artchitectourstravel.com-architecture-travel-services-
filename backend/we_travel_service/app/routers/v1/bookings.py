from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from ...db_config import get_db
from ... import schemas
from ...crud import BookingCRUD, InvoiceCRUD
from ...services import BookingService
from ...middleware.auth import get_current_user
from ...models import User, UserRole

router = APIRouter()


@router.post("", response_model=schemas.BookingResponse, status_code=201)
def create_booking(
    data: schemas.BookingCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return BookingService.create_booking(db, data, customer_id=current_user.id)


@router.get("", response_model=List[schemas.BookingResponse])
def list_bookings(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role == UserRole.ADMIN:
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
    if current_user.role != UserRole.ADMIN and booking.customer_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    return booking


@router.put("/{booking_id}/status", response_model=schemas.BookingResponse)
def update_booking_status(
    booking_id: str,
    data: schemas.BookingStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin access required")
    booking = BookingCRUD.get_by_id(db, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    return BookingCRUD.update_status(db, booking, data.status)


@router.delete("/{booking_id}", status_code=204)
def cancel_booking(
    booking_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = BookingCRUD.get_by_id(db, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if current_user.role != UserRole.ADMIN and booking.customer_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    BookingService.cancel_booking(db, booking_id)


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
    if current_user.role != UserRole.ADMIN and booking.customer_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    return BookingCRUD.add_participant(db, booking_id, data.model_dump())


@router.get("/{booking_id}/participants", response_model=List[schemas.BookingParticipantResponse])
def list_participants(
    booking_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = BookingCRUD.get_by_id(db, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if current_user.role != UserRole.ADMIN and booking.customer_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    return BookingCRUD.get_participants(db, booking_id)


@router.get("/{booking_id}/invoice", response_model=schemas.InvoiceResponse)
def get_invoice(
    booking_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = BookingCRUD.get_by_id(db, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    if current_user.role != UserRole.ADMIN and booking.customer_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    invoice = InvoiceCRUD.get_by_booking(db, booking_id)
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice

from datetime import date, timedelta, datetime
import random
import string
import uuid
from typing import List, Optional
from sqlalchemy.orm import Session
from . import models, schemas

def generate_booking_reference() -> str:
    year = date.today().year
    rand_part = ''.join(random.choices(string.ascii_uppercase + string.digits, k=5))
    return f"AT-{year}-{rand_part}"

def get_booking(db: Session, booking_id: uuid.UUID) -> Optional[models.Booking]:
    return db.query(models.Booking).filter(models.Booking.id == booking_id).first()

def get_booking_by_ref(db: Session, reference: str) -> Optional[models.Booking]:
    return db.query(models.Booking).filter(models.Booking.booking_reference == reference).first()

def create_booking(
    db: Session,
    booking_schema: schemas.BookingCreateSchema,
    total_price: float,
    deposit_amount: float,
    departure_start_date: date
) -> models.Booking:
    ref = generate_booking_reference()
    db_booking = models.Booking(
        booking_reference=ref,
        customer_id=booking_schema.customer_id,
        departure_id=booking_schema.departure_id,
        status="pending",
        total_price=total_price,
        amount_paid=0.0,
        currency="USD"
    )
    db.add(db_booking)
    db.commit()
    db.refresh(db_booking)

    # 1. Create passengers
    for p in booking_schema.passengers:
        db_passenger = models.Passenger(
            booking_id=db_booking.id,
            first_name=p.first_name,
            last_name=p.last_name,
            email=p.email,
            date_of_birth=p.date_of_birth,
            passport_number=p.passport_number,
            passport_expiry=p.passport_expiry,
            dietary_requirements=p.dietary_requirements,
            medical_notes=p.medical_notes,
            is_primary_contact=p.is_primary_contact
        )
        db.add(db_passenger)

    # 2. Create booking addons
    for a in booking_schema.addons:
        # Note: price_charged is resolved in main.py by fetching catalogue price
        pass

    # 3. Create payment schedule (Deposit and Balance)
    # Deposit schedule (due today)
    deposit_schedule = models.PaymentSchedule(
        booking_id=db_booking.id,
        due_date=date.today(),
        amount_due=deposit_amount,
        amount_paid=0.0,
        status="unpaid"
    )
    db.add(deposit_schedule)

    # Balance schedule (due 30 days before departure start date)
    balance_amount = total_price - deposit_amount
    if balance_amount > 0:
        balance_due_date = max(date.today(), departure_start_date - timedelta(days=30))
        balance_schedule = models.PaymentSchedule(
            booking_id=db_booking.id,
            due_date=balance_due_date,
            amount_due=balance_amount,
            amount_paid=0.0,
            status="unpaid"
        )
        db.add(balance_schedule)

    db.commit()
    db.refresh(db_booking)
    return db_booking

def record_payment(
    db: Session,
    booking_id: uuid.UUID,
    transaction_id: str,
    payment_method: str,
    amount: float,
    currency: str
) -> models.Payment:
    # 1. Check if transaction already exists
    existing = db.query(models.Payment).filter(models.Payment.transaction_id == transaction_id).first()
    if existing:
        return existing

    # 2. Find unpaid schedules for this booking to attribute the payment
    schedules = db.query(models.PaymentSchedule).filter(
        models.PaymentSchedule.booking_id == booking_id,
        models.PaymentSchedule.status != "paid"
    ).order_by(models.PaymentSchedule.due_date.asc()).all()

    booking = db.query(models.Booking).filter(models.Booking.id == booking_id).first()
    
    # 3. Allocate paid amount across due schedules
    allocated_schedule_id = None
    remaining_payment = amount
    
    for sched in schedules:
        due = sched.amount_due - sched.amount_paid
        if due <= 0:
            continue
            
        if remaining_payment >= due:
            sched.amount_paid = sched.amount_due
            sched.status = "paid"
            remaining_payment -= due
            allocated_schedule_id = sched.id
        else:
            sched.amount_paid += remaining_payment
            sched.status = "partial"
            remaining_payment = 0
            allocated_schedule_id = sched.id
            break
            
    # Create payment record
    db_payment = models.Payment(
        booking_id=booking_id,
        payment_schedule_id=allocated_schedule_id,
        transaction_id=transaction_id,
        payment_method=payment_method,
        amount=amount,
        currency=currency,
        status="succeeded"
    )
    db.add(db_payment)

    # 4. Update booking totals
    booking.amount_paid += amount
    if booking.amount_paid >= booking.total_price:
        booking.status = "confirmed" # fully paid/confirmed
    elif booking.amount_paid >= booking.total_price * 0.15:
        booking.status = "confirmed" # deposit paid, now active
    
    db.commit()
    db.refresh(db_payment)
    return db_payment

def create_invoice(db: Session, booking_id: uuid.UUID, subtotal: float, tax_amount: float, total: float) -> models.Invoice:
    inv_num = f"INV-{datetime.utcnow().strftime('%Y%m%d')}-{random.randint(1000, 9999)}"
    db_invoice = models.Invoice(
        invoice_number=inv_num,
        booking_id=booking_id,
        subtotal=subtotal,
        tax_amount=tax_amount,
        total=total,
        status="issued",
        issued_at=datetime.utcnow()
    )
    db.add(db_invoice)
    db.commit()
    db.refresh(db_invoice)
    return db_invoice

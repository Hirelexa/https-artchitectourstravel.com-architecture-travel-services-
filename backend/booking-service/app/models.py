import uuid
from sqlalchemy import Column, String, Integer, Float, Date, DateTime, ForeignKey, JSON, Boolean, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from backend.database import Base

class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = {"schema": "booking"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    booking_reference = Column(String, unique=True, index=True, nullable=False)
    customer_id = Column(UUID(as_uuid=True), index=True, nullable=False)
    departure_id = Column(UUID(as_uuid=True), index=True, nullable=False)
    status = Column(String, default="pending", nullable=False) # pending, confirmed, completed, cancelled
    total_price = Column(Float, nullable=False)
    amount_paid = Column(Float, default=0.0, nullable=False)
    currency = Column(String, default="USD", nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    passengers = relationship("Passenger", back_populates="booking", cascade="all, delete-orphan")
    addons = relationship("BookingAddon", back_populates="booking", cascade="all, delete-orphan")
    payments = relationship("Payment", back_populates="booking", cascade="all, delete-orphan")
    payment_schedules = relationship("PaymentSchedule", back_populates="booking", cascade="all, delete-orphan")
    invoices = relationship("Invoice", back_populates="booking", cascade="all, delete-orphan")

class Passenger(Base):
    __tablename__ = "passengers"
    __table_args__ = {"schema": "booking"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    booking_id = Column(UUID(as_uuid=True), ForeignKey("booking.bookings.id", ondelete="CASCADE"), nullable=False)
    first_name = Column(String, nullable=False)
    last_name = Column(String, nullable=False)
    email = Column(String, nullable=False)
    date_of_birth = Column(Date, nullable=False)
    passport_number = Column(String, nullable=False)
    passport_expiry = Column(Date, nullable=False)
    dietary_requirements = Column(Text, nullable=True)
    medical_notes = Column(Text, nullable=True)
    is_primary_contact = Column(Boolean, default=False, nullable=False)

    booking = relationship("Booking", back_populates="passengers")

class BookingAddon(Base):
    __tablename__ = "booking_addons"
    __table_args__ = {"schema": "booking"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    booking_id = Column(UUID(as_uuid=True), ForeignKey("booking.bookings.id", ondelete="CASCADE"), nullable=False)
    addon_id = Column(UUID(as_uuid=True), nullable=False) # References catalogue addon ID
    quantity = Column(Integer, default=1, nullable=False)
    price_charged = Column(Float, nullable=False)

    booking = relationship("Booking", back_populates="addons")

class PaymentSchedule(Base):
    __tablename__ = "payment_schedules"
    __table_args__ = {"schema": "booking"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    booking_id = Column(UUID(as_uuid=True), ForeignKey("booking.bookings.id", ondelete="CASCADE"), nullable=False)
    due_date = Column(Date, nullable=False)
    amount_due = Column(Float, nullable=False)
    amount_paid = Column(Float, default=0.0, nullable=False)
    status = Column(String, default="unpaid", nullable=False) # unpaid, paid, overdue

    booking = relationship("Booking", back_populates="payment_schedules")
    payments = relationship("Payment", back_populates="payment_schedule")

class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = {"schema": "booking"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    booking_id = Column(UUID(as_uuid=True), ForeignKey("booking.bookings.id", ondelete="CASCADE"), nullable=False)
    payment_schedule_id = Column(UUID(as_uuid=True), ForeignKey("booking.payment_schedules.id", ondelete="SET NULL"), nullable=True)
    transaction_id = Column(String, unique=True, index=True, nullable=False)
    payment_method = Column(String, nullable=False) # stripe, paypal, bank_transfer
    amount = Column(Float, nullable=False)
    currency = Column(String, default="USD", nullable=False)
    status = Column(String, default="pending", nullable=False) # pending, succeeded, failed
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    booking = relationship("Booking", back_populates="payments")
    payment_schedule = relationship("PaymentSchedule", back_populates="payments")
    refunds = relationship("Refund", back_populates="payment", cascade="all, delete-orphan")

class Refund(Base):
    __tablename__ = "refunds"
    __table_args__ = {"schema": "booking"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    payment_id = Column(UUID(as_uuid=True), ForeignKey("booking.payments.id", ondelete="CASCADE"), nullable=False)
    amount = Column(Float, nullable=False)
    refund_reason = Column(String, nullable=True)
    status = Column(String, default="pending", nullable=False) # pending, succeeded, failed
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    payment = relationship("Payment", back_populates="refunds")

class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = {"schema": "booking"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_number = Column(String, unique=True, index=True, nullable=False)
    booking_id = Column(UUID(as_uuid=True), ForeignKey("booking.bookings.id", ondelete="CASCADE"), nullable=False)
    vat_number = Column(String, nullable=True)
    billing_details = Column(JSON, nullable=True)
    subtotal = Column(Float, nullable=False)
    tax_amount = Column(Float, nullable=False)
    total = Column(Float, nullable=False)
    status = Column(String, default="draft", nullable=False) # draft, issued, paid
    pdf_url = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    issued_at = Column(DateTime(timezone=True), nullable=True)

    booking = relationship("Booking", back_populates="invoices")

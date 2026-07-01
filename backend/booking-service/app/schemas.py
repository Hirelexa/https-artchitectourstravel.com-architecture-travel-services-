from datetime import date, datetime
from typing import List, Optional
from uuid import UUID
from pydantic import BaseModel, EmailStr

class PassengerSchema(BaseModel):
    first_name: str
    last_name: str
    email: EmailStr
    date_of_birth: date
    passport_number: str
    passport_expiry: date
    dietary_requirements: Optional[str] = None
    medical_notes: Optional[str] = None
    is_primary_contact: bool = False

class BookingAddonCreateSchema(BaseModel):
    addon_id: UUID
    quantity: int = 1

class BookingCreateSchema(BaseModel):
    departure_id: UUID
    customer_id: UUID
    passengers: List[PassengerSchema]
    addons: List[BookingAddonCreateSchema] = []

class PassengerResponseSchema(PassengerSchema):
    id: UUID
    booking_id: UUID

    class Config:
        from_attributes = True

class BookingAddonResponseSchema(BaseModel):
    id: UUID
    addon_id: UUID
    quantity: int
    price_charged: float

    class Config:
        from_attributes = True

class PaymentScheduleSchema(BaseModel):
    id: UUID
    due_date: date
    amount_due: float
    amount_paid: float
    status: str

    class Config:
        from_attributes = True

class PaymentSchema(BaseModel):
    id: UUID
    transaction_id: str
    payment_method: str
    amount: float
    currency: str
    status: str
    created_at: datetime

    class Config:
        from_attributes = True

class InvoiceResponseSchema(BaseModel):
    id: UUID
    invoice_number: str
    vat_number: Optional[str]
    billing_details: Optional[dict]
    subtotal: float
    tax_amount: float
    total: float
    status: str
    pdf_url: Optional[str]
    created_at: datetime
    issued_at: Optional[datetime]

    class Config:
        from_attributes = True

class BookingResponseSchema(BaseModel):
    id: UUID
    booking_reference: str
    customer_id: UUID
    departure_id: UUID
    status: str
    total_price: float
    amount_paid: float
    currency: str
    created_at: datetime
    updated_at: datetime
    passengers: List[PassengerResponseSchema] = []
    addons: List[BookingAddonResponseSchema] = []
    payment_schedules: List[PaymentScheduleSchema] = []
    payments: List[PaymentSchema] = []

    class Config:
        from_attributes = True

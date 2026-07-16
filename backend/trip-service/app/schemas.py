from datetime import datetime
from typing import List, Optional
from uuid import UUID
from pydantic import BaseModel, EmailStr, Field, field_validator


# ---------------------------------------------------------------------------
# Trip (list + detail) — field names match the frontend JSON contract exactly
# ---------------------------------------------------------------------------

class TripMapSchema(BaseModel):
    x: float
    y: float


class TripCreateSchema(BaseModel):
    slug: str
    destination: str
    country: str
    region: Optional[str] = None
    image: str
    month: str
    dates: str
    price: str
    status: str
    duration: Optional[str] = None
    map: Optional[TripMapSchema] = None

    intro: str
    participants: str
    highlightsTag: str

    program: List["TripProgramDaySchema"] = []
    highlights: List[str] = []
    hotels: List[str] = []
    bookingConditions: List[str] = []
    cancellation: List[str] = []
    included: List[str] = []
    notIncluded: List[str] = []
    addons: List[str] = []


class TripProgramDaySchema(BaseModel):
    date: str
    title: str
    body: str


TripCreateSchema.model_rebuild()


class TripSummaryResponseSchema(BaseModel):
    slug: str
    destination: str
    country: str
    image: str
    month: str
    dates: str
    price: str
    status: str
    duration: Optional[str] = None
    map: Optional[TripMapSchema] = None


class TripListMetaSchema(BaseModel):
    total: int
    page: int
    limit: int


class TripListResponseSchema(BaseModel):
    data: List[TripSummaryResponseSchema]
    meta: TripListMetaSchema


class TripDetailResponseSchema(TripSummaryResponseSchema):
    intro: str
    participants: str
    highlightsTag: str
    program: List[TripProgramDaySchema]
    highlights: List[str]
    hotels: List[str]
    bookingConditions: List[str]
    cancellation: List[str]
    included: List[str]
    notIncluded: List[str]
    addons: List[str]


# ---------------------------------------------------------------------------
# Booking
# ---------------------------------------------------------------------------

class BookingCreateSchema(BaseModel):
    tripSlug: str
    name: str
    email: EmailStr
    phone: str
    travelers: int = Field(..., gt=0)
    paymentMethod: str
    paymentToken: Optional[str] = None

    @field_validator("paymentMethod")
    @classmethod
    def validate_payment_method(cls, v: str) -> str:
        if v not in ("card", "bank"):
            raise ValueError("paymentMethod must be 'card' or 'bank'")
        return v


class BookingResponseSchema(BaseModel):
    id: str
    status: str
    message: str


# ---------------------------------------------------------------------------
# Inquiry (contact form)
# ---------------------------------------------------------------------------

class InquiryCreateSchema(BaseModel):
    firstName: str
    lastName: str
    email: EmailStr
    phone: str
    destination: Optional[str] = None
    groupSize: Optional[int] = None
    inquiryType: str
    message: str
    language: str
    subscribeNewsletter: bool = False


class InquiryResponseSchema(BaseModel):
    id: str
    status: str


# ---------------------------------------------------------------------------
# Newsletter
# ---------------------------------------------------------------------------

class NewsletterCreateSchema(BaseModel):
    email: EmailStr


class NewsletterResponseSchema(BaseModel):
    status: str

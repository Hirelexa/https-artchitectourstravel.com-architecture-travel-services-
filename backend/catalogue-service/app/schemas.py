from datetime import date, datetime
from typing import List, Optional
from uuid import UUID
from pydantic import BaseModel, Field, model_validator

class DestinationBase(BaseModel):
    name: str
    slug: str
    country: str
    description: Optional[str] = None
    image_url: Optional[str] = None
    images: Optional[List[str]] = []

class DestinationCreateSchema(DestinationBase):
    pass

class DestinationResponseSchema(DestinationBase):
    id: UUID

    class Config:
        from_attributes = True

class AddonBase(BaseModel):
    name: str
    description: Optional[str] = None
    price: float
    is_per_day: bool = False

class AddonResponseSchema(AddonBase):
    id: UUID
    trip_id: UUID

    class Config:
        from_attributes = True

class PricingRuleBase(BaseModel):
    name: str
    adjustment_type: str # e.g. "discount_percent", "surcharge_fixed"
    adjustment_value: float
    valid_from: datetime
    valid_to: datetime

class PricingRuleResponseSchema(PricingRuleBase):
    id: UUID
    departure_id: UUID

    class Config:
        from_attributes = True

class DepartureBase(BaseModel):
    start_date: date
    end_date: date
    base_price: float
    deposit_amount: float
    max_slots: int

class DepartureCreateSchema(DepartureBase):
    trip_id: UUID

    @model_validator(mode="after")
    def validate_dates(self) -> 'DepartureCreateSchema':
        if self.start_date < date.today():
            raise ValueError("Start date must be in the future")
        if self.end_date <= self.start_date:
            raise ValueError("End date must be after start date")
        return self

class DepartureResponseSchema(DepartureBase):
    id: UUID
    trip_id: UUID
    booked_slots: int
    status: str

    class Config:
        from_attributes = True

class TripCreateSchema(BaseModel):
    destination_id: UUID
    title: str
    slug: str
    description: Optional[str] = None
    duration_days: int = Field(..., gt=0)
    itinerary: List[str] = []
    inclusions: List[str] = []
    exclusions: List[str] = []
    difficulty_level: str

class TripResponseSchema(BaseModel):
    id: UUID
    destination_id: UUID
    title: str
    slug: str
    description: Optional[str] = None
    duration_days: int
    itinerary: Optional[List[str]] = []
    inclusions: Optional[List[str]] = []
    exclusions: Optional[List[str]] = []
    difficulty_level: Optional[str] = None
    created_at: datetime
    destination: DestinationResponseSchema
    departures: List[DepartureResponseSchema] = []
    addons: List[AddonResponseSchema] = []

    class Config:
        from_attributes = True

class AvailabilityResponseSchema(BaseModel):
    departure_id: UUID
    max_slots: int
    booked_slots: int
    remaining_slots: int

"""Pydantic v2 request/response schemas for the Aramix flight integration."""
from datetime import date, datetime
from typing import List, Optional, Literal

from pydantic import BaseModel, Field, field_validator


# ── search ──────────────────────────────────────────────────────────────
class FlightSegmentIn(BaseModel):
    origin: str = Field(..., min_length=3, max_length=3)
    destination: str = Field(..., min_length=3, max_length=3)
    departure_date: date

    @field_validator("origin", "destination")
    @classmethod
    def _iata(cls, v: str) -> str:
        v = v.upper()
        if not v.isalpha():
            raise ValueError("must be a 3-letter IATA code")
        return v


class FlightPaxIn(BaseModel):
    adults: int = Field(1, ge=1, le=9)
    children: int = Field(0, ge=0, le=8)
    infants: int = Field(0, ge=0, le=8)
    # Residents get the SARA-verified discount at booking; the search itself sends
    # only the per-traveler IsResident flag (Aramix has no youth type — fold
    # youths into adults before building this).
    adult_residents: int = Field(0, ge=0, le=9)
    child_residents: int = Field(0, ge=0, le=8)
    infant_residents: int = Field(0, ge=0, le=8)


class FlightSearchRequest(BaseModel):
    segments: List[FlightSegmentIn] = Field(..., min_length=1, max_length=6)
    pax: FlightPaxIn = FlightPaxIn()
    include_lowcost: bool = False
    include_ndc: Literal["SinNDC", "ConNDC", "SoloNDC"] = "SinNDC"
    direct_only: bool = False
    multi_segment: bool = False       # force AirAvailMultiSegmentSearch
    trip_id: Optional[str] = None


class FlightOfferOut(BaseModel):
    id: str
    provider: str
    marketing_carrier: Optional[str] = None
    fare_type: Optional[str] = None
    total_amount: Optional[float] = None
    total_agency_amount: Optional[float] = None
    currency: str = "EUR"
    is_fare_families: bool = False
    is_resident_destination: bool = False
    mandatory_tsa: bool = False
    transit_usa: bool = False
    ticket_issue_date_limit: Optional[datetime] = None
    segments: list = []
    baggage: list = []
    taxes: list = []

    model_config = {"from_attributes": True}

    @field_validator("provider", mode="before")
    @classmethod
    def _enum_value(cls, v):
        return getattr(v, "value", v)

    @field_validator("segments", "baggage", "taxes", mode="before")
    @classmethod
    def _json_list(cls, v):
        import json
        if isinstance(v, str):
            try:
                return json.loads(v)
            except Exception:
                return []
        return v or []


class FlightSearchResponse(BaseModel):
    search_id: str
    request_id: Optional[str] = None
    provider_available: bool = True
    offers: List[FlightOfferOut] = []


# ── booking ─────────────────────────────────────────────────────────────
class FlightTravelerIn(BaseModel):
    traveler_id: int = Field(..., ge=1)
    type: Literal["ADT", "CHD", "INF"] = "ADT"
    title: Optional[str] = None
    first_name: str
    last_name: str
    birth_date: Optional[str] = None            # YYYY-MM-DD
    document_type: Optional[str] = None
    document_number: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None                 # Type|IntlCode|AreaCode|Number|Ext
    is_resident: bool = False
    resident_document_type: Optional[str] = None
    resident_city_code: Optional[str] = None
    baggage_selection: Optional[list] = None


class FlightBookingCreateRequest(BaseModel):
    offer_id: str
    travelers: List[FlightTravelerIn] = Field(..., min_length=1)
    payment_form: Optional[str] = None          # defaults to settings.ARAMIX_PAYMENT_FORM
    fare_families_description: Optional[List[str]] = None
    trip_id: Optional[str] = None
    mot_booking_id: Optional[str] = None
    we_travel_booking_id: Optional[str] = None


class MarkToTicketingRequest(BaseModel):
    accept_amount_difference: Optional[float] = None   # W001_DIFFEMB two-step


class UpdatePriceRequest(BaseModel):
    accept: bool = False
    agency_net_amount: Optional[float] = None          # ImporteNetoAgencia (2nd call)


class FlightTravelerOut(BaseModel):
    traveler_id: Optional[int] = None
    type: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    ticket_number: Optional[str] = None
    ticket_amount: Optional[float] = None

    model_config = {"from_attributes": True}


class FlightBookingOut(BaseModel):
    id: str
    provider: str
    state: str
    aramix_booking_id: Optional[str] = None
    booking_reference: Optional[str] = None
    travelfusion_status: Optional[str] = None
    amount_total: Optional[float] = None
    amount_agency: Optional[float] = None
    currency: str = "EUR"
    amount_difference: Optional[float] = None
    ticket_issue_date_limit: Optional[datetime] = None
    trip_id: Optional[str] = None
    mot_booking_id: Optional[str] = None
    last_error_message: Optional[str] = None
    travelers: List[FlightTravelerOut] = []

    model_config = {"from_attributes": True}

    @field_validator("provider", "state", mode="before")
    @classmethod
    def _enum_value(cls, v):
        return getattr(v, "value", v)

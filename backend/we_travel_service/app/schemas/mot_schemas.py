"""Pydantic schemas for the standalone "Make Your Own Trip" (MOT) product.

MOT is a separate entity: its own catalogue, admin CRUD, bookings and payments.
Nothing here references the regular `trips` / `bookings` tables.
"""
from pydantic import BaseModel, Field, field_validator, model_validator, EmailStr
from typing import List, Optional, Dict, Any
from datetime import datetime, date


VALID_MONTHS = {
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
}
VALID_WEEKDAYS = {
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
}
_ACTIVITY = "^(LOW|MEDIUM|HIGH)$"
_ADDON_UNIT = "^(PER_PERSON|PER_BOOKING|PER_ROOM|PER_NIGHT)$"
_ADDON_CAT = "^(ROOM_UPGRADE|TRANSFER|DINNER|INSURANCE|ESIM|OTHER)$"
_MOT_STATUS = "^(DRAFT|PUBLISHED|ARCHIVED)$"


# ── shared sub-objects ──────────────────────────────────────────────────────────
class CityNightItem(BaseModel):
    city: str = Field(..., min_length=1, max_length=100)
    country: Optional[str] = Field(None, max_length=120)
    nights: int = Field(..., ge=1, le=60)


class PaymentTemplateRow(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    kind: str = Field("installment", pattern="^(deposit|at_reservation|installment|final)$")
    offset_days: int = Field(0, ge=0, le=3650)          # days before start_date the payment is due
    percent: Optional[float] = Field(None, ge=0, le=100)  # % of the balance-after-deposit
    amount: Optional[float] = Field(None, ge=0)           # fixed amount (overrides percent)


class MOTPackageRow(BaseModel):
    """A selectable trip package. Its `price` replaces the trip's `starting_price`
    as the per-person land base when the customer picks it on the wizard."""
    id: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=200)
    price: float = Field(0.0, ge=0.0)                     # per person, land only
    description: Optional[str] = None
    deposit_amount: Optional[float] = Field(None, ge=0.0)  # per person; falls back to trip deposit
    currency: str = Field("EUR", min_length=3, max_length=3)
    min_pax: Optional[int] = Field(None, ge=1, le=100)
    max_pax: Optional[int] = Field(None, ge=1, le=100)


# ── admin-curated hotels (replaces the old live Booking.com search) ───────────
class MOTHotelRow(BaseModel):
    id: Optional[str] = None
    city: str = Field(..., min_length=1, max_length=100)
    name: str = Field(..., min_length=1, max_length=200)
    location: Optional[str] = Field(None, max_length=200)
    price_per_night: float = Field(0.0, ge=0.0)
    currency: str = Field("EUR", min_length=3, max_length=3)
    rating: float = Field(4.5, ge=0.0, le=10.0)
    image_url: Optional[str] = None
    # Bed configuration of the offered room, set by the admin. None = not specified
    # (the wizard then says so instead of guessing).
    bed_type: Optional[str] = Field(None, pattern="^(SINGLE|DOUBLE|TWIN|TRIPLE)$")


# ── add-ons ────────────────────────────────────────────────────────────────────
class MOTAddonIn(BaseModel):
    id: Optional[str] = None
    title: str = Field(..., min_length=2, max_length=200)
    description: Optional[str] = None
    image_url: Optional[str] = None
    price: float = Field(0.0, ge=0.0)
    currency: str = Field("EUR", min_length=3, max_length=3)
    pricing_type: str = Field("PER_PERSON", pattern=_ADDON_UNIT)
    category: str = Field("OTHER", pattern=_ADDON_CAT)
    is_default: bool = False
    max_quantity: int = Field(10, ge=1, le=99)
    sort_order: int = 0
    is_active: bool = True


class MOTAddonOut(MOTAddonIn):
    id: str
    config_id: str
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# ── itinerary + highlights ────────────────────────────────────────────────────
class MOTItineraryDayIn(BaseModel):
    id: Optional[str] = None
    day_number: int = Field(..., ge=1, le=60)
    title: Optional[str] = Field(None, max_length=200)
    body: Optional[str] = None
    image_url: Optional[str] = None


class MOTItineraryDayOut(MOTItineraryDayIn):
    id: str

    class Config:
        from_attributes = True


class MOTHighlightIn(BaseModel):
    id: Optional[str] = None
    sort_order: int = 0
    title: Optional[str] = Field(None, max_length=200)
    description: Optional[str] = None
    image_url: Optional[str] = None


class MOTHighlightOut(MOTHighlightIn):
    id: str

    class Config:
        from_attributes = True


# ── admin: create / update a MOT trip ─────────────────────────────────────────
class MOTTripWriteBase(BaseModel):
    title: str = Field(..., min_length=2, max_length=200)
    slug: Optional[str] = Field(None, max_length=200)
    destination: Optional[str] = Field(None, max_length=200)
    country: Optional[str] = Field(None, max_length=120)
    summary: Optional[str] = None
    hero_image: Optional[str] = None
    gallery: List[str] = []
    currency: str = Field("EUR", min_length=3, max_length=3)
    status: str = Field("DRAFT", pattern=_MOT_STATUS)

    min_days: int = Field(1, ge=1, le=60)
    starting_price: float = Field(0.0, ge=0.0)
    season_months: List[str] = []
    start_weekdays: List[str] = []
    booking_lead_days: int = Field(90, ge=0, le=365)
    min_pax: int = Field(1, ge=1, le=100)
    max_pax: int = Field(20, ge=1, le=100)
    activity_level: str = Field("MEDIUM", pattern=_ACTIVITY)
    city_nights: List[CityNightItem] = []

    deposit_per_person: float = Field(0.0, ge=0.0)
    pre_night_price_per_person: float = Field(0.0, ge=0.0)
    booking_conditions: List[str] = []
    cancellation_terms: List[str] = []
    included: List[str] = []
    not_included: List[str] = []
    transportation: Optional[str] = None
    payment_schedule_template: List[PaymentTemplateRow] = []
    packages: List[MOTPackageRow] = []
    duration_flex_days: int = Field(0, ge=0, le=60)
    extra_night_land_price_per_person: float = Field(0.0, ge=0.0)
    flight_service_fee: float = Field(80.0, ge=0.0)
    flight_card_fee_percent: float = Field(2.5, ge=0.0, le=100)
    hotels: List[MOTHotelRow] = []
    co2_min_amount: float = Field(1.0, ge=0.0)
    co2_max_amount: float = Field(10000.0, ge=0.0)
    is_mot_enabled: bool = True

    @field_validator("season_months")
    def _months(cls, v):
        for m in v:
            if m.capitalize() not in VALID_MONTHS:
                raise ValueError(f"Invalid month name: {m}")
        return [m.capitalize() for m in v]

    @field_validator("start_weekdays")
    def _weekdays(cls, v):
        for w in v:
            if w.capitalize() not in VALID_WEEKDAYS:
                raise ValueError(f"Invalid weekday name: {w}")
        return [w.capitalize() for w in v]

    @field_validator("max_pax")
    def _pax_order(cls, v, info):
        lo = info.data.get("min_pax") or 1
        if v < lo:
            raise ValueError("max_pax must be >= min_pax")
        return v

    @field_validator("co2_max_amount")
    def _co2_order(cls, v, info):
        lo = info.data.get("co2_min_amount") or 0.0
        if v < lo:
            raise ValueError("co2_max_amount must be >= co2_min_amount")
        return v


class MOTTripCreate(MOTTripWriteBase):
    pass


class MOTTripUpdate(MOTTripWriteBase):
    # everything optional-by-tolerance on update; the router merges onto the row
    title: Optional[str] = Field(None, min_length=2, max_length=200)


class MOTTripAdminOut(BaseModel):
    id: str
    slug: str
    title: str
    destination: Optional[str] = None
    country: Optional[str] = None
    summary: Optional[str] = None
    hero_image: Optional[str] = None
    gallery: List[str] = []
    currency: str = "EUR"
    status: str = "DRAFT"
    min_days: int = 1
    starting_price: float = 0.0
    season_months: List[str] = []
    start_weekdays: List[str] = []
    booking_lead_days: int = 0
    min_pax: int = 1
    max_pax: int = 20
    activity_level: str = "MEDIUM"
    city_nights: List[CityNightItem] = []
    deposit_per_person: float = 0.0
    pre_night_price_per_person: float = 0.0
    booking_conditions: List[str] = []
    cancellation_terms: List[str] = []
    included: List[str] = []
    not_included: List[str] = []
    transportation: Optional[str] = None
    payment_schedule_template: List[PaymentTemplateRow] = []
    packages: List[MOTPackageRow] = []
    duration_flex_days: int = 0
    extra_night_land_price_per_person: float = 0.0
    flight_service_fee: float = 80.0
    flight_card_fee_percent: float = 2.5
    hotels: List[MOTHotelRow] = []
    co2_min_amount: float = 1.0
    co2_max_amount: float = 10000.0
    is_mot_enabled: bool = True
    addons: List[MOTAddonOut] = []
    itinerary: List[MOTItineraryDayOut] = []
    highlights: List[MOTHighlightOut] = []
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class MOTTripListItem(BaseModel):
    id: str
    slug: str
    title: str
    destination: Optional[str] = None
    status: str
    currency: str = "EUR"
    starting_price: float = 0.0
    min_days: int = 1
    hero_image: Optional[str] = None
    gallery: List[str] = []
    is_mot_enabled: bool = True
    updated_at: Optional[datetime] = None


# ── public: landing payload ───────────────────────────────────────────────────
class MOTTripPublicOut(BaseModel):
    id: str
    slug: str
    title: str
    destination: Optional[str] = None
    country: Optional[str] = None
    summary: Optional[str] = None
    hero_image: Optional[str] = None
    gallery: List[str] = []
    currency: str = "EUR"
    min_days: int = 1
    starting_price: float = 0.0
    season_months: List[str] = []
    start_weekdays: List[str] = []
    booking_lead_days: int = 0
    min_pax: int = 1
    max_pax: int = 20
    activity_level: str = "MEDIUM"
    city_nights: List[CityNightItem] = []
    deposit_per_person: float = 0.0
    pre_night_price_per_person: float = 0.0
    booking_conditions: List[str] = []
    cancellation_terms: List[str] = []
    included: List[str] = []
    not_included: List[str] = []
    transportation: Optional[str] = None
    packages: List[MOTPackageRow] = []
    duration_flex_days: int = 0
    extra_night_land_price_per_person: float = 0.0
    flight_service_fee: float = 80.0
    flight_card_fee_percent: float = 2.5
    hotels: List[MOTHotelRow] = []
    co2_min_amount: float = 1.0
    co2_max_amount: float = 10000.0
    addons: List[MOTAddonOut] = []
    itinerary: List[MOTItineraryDayOut] = []
    highlights: List[MOTHighlightOut] = []
    # QA 12/12 #3: Site settings → Booking defaults → insurance clauses PDF.
    insurance_clauses_url: Optional[str] = None


class MOTAvailableDatesOut(BaseModel):
    slug: str
    year: int
    allowed_months: List[str]
    allowed_weekdays: List[str]
    min_lead_days: int
    available_dates: List[str]


# ── hotel search (filters the admin-curated hotels_json by city) ──────────────
class MOTHotelSearchRequest(BaseModel):
    slug: str = Field(..., min_length=1, max_length=200)
    city: str = Field(..., min_length=2, max_length=100)
    checkin: date
    checkout: date
    guests: int = Field(1, ge=1, le=50)
    rooms: int = Field(1, ge=1, le=25)

    @field_validator("checkout")
    def _after(cls, v, info):
        ci = info.data.get("checkin")
        if ci and v <= ci:
            raise ValueError("checkout must be after checkin")
        return v


class MOTFlightPax(BaseModel):
    adults: int = Field(1, ge=1, le=9)
    children: int = Field(0, ge=0, le=8)
    youths: int = Field(0, ge=0, le=8)          # Aramix has no youth type -> folded into adults
    infants: int = Field(0, ge=0, le=8)
    adult_residents: int = Field(0, ge=0, le=9)
    child_residents: int = Field(0, ge=0, le=8)
    youth_residents: int = Field(0, ge=0, le=8)
    infant_residents: int = Field(0, ge=0, le=8)


class MOTFlightLeg(BaseModel):
    origin: str = Field(..., min_length=3, max_length=3)
    destination: str = Field(..., min_length=3, max_length=3)
    departure_date: date

    @field_validator("origin", "destination")
    def _iata(cls, v):
        return v.upper()


class MOTFlightSearchRequest(BaseModel):
    # New rich form
    legs: List[MOTFlightLeg] = Field(default_factory=list, max_length=6)
    pax: Optional[MOTFlightPax] = None
    return_date: Optional[date] = None
    one_way: bool = False
    direct_only: bool = False
    low_cost: bool = True
    multi_destination: bool = False
    # Preferred cabin. Aramix availability has no cabin filter, so results are
    # filtered after the search (other cabins come back as alternatives).
    cabin_class: Optional[str] = Field(None, pattern="^(ECONOMY|PREMIUM_ECONOMY|BUSINESS|FIRST)$")

    # Legacy single-flight fields (kept so older callers keep working)
    origin: Optional[str] = None
    destination: Optional[str] = None
    departure_date: Optional[date] = None
    passengers: Optional[int] = Field(None, ge=1, le=50)

    @model_validator(mode="after")
    def _normalise(self):
        if not self.legs:
            if not (self.origin and self.destination and self.departure_date):
                raise ValueError("Provide legs[] or origin/destination/departure_date")
            self.legs = [MOTFlightLeg(origin=self.origin, destination=self.destination,
                                      departure_date=self.departure_date)]
        # single round-trip convenience: append the return leg
        if len(self.legs) == 1 and self.return_date and not self.one_way and not self.multi_destination:
            first = self.legs[0]
            self.legs.append(MOTFlightLeg(origin=first.destination, destination=first.origin,
                                          departure_date=self.return_date))
        # Aramix only answers "no flights" for these, so reject them with a clear reason.
        today = date.today()
        for i, leg in enumerate(self.legs, start=1):
            if leg.departure_date < today:
                raise ValueError(f"Flight leg {i}: the departure date is in the past.")
            if leg.origin == leg.destination:
                raise ValueError(f"Flight leg {i}: origin and destination are the same airport.")
            if i > 1 and leg.departure_date < self.legs[i - 2].departure_date:
                raise ValueError(f"Flight leg {i} departs before flight leg {i - 1}.")
        if self.pax is None:
            self.pax = MOTFlightPax(adults=self.passengers or 1)
        return self

    def to_service_kwargs(self) -> dict:
        p = self.pax or MOTFlightPax()
        return {
            "segments": [{"origin": l.origin, "destination": l.destination,
                          "departure_date": l.departure_date} for l in self.legs],
            "pax": {
                "adults": p.adults + p.youths,     # youths ride as adults
                "children": p.children,
                "infants": p.infants,
                "adult_residents": min(p.adults + p.youths, p.adult_residents + p.youth_residents),
                "child_residents": p.child_residents,
                "infant_residents": p.infant_residents,
            },
            "one_way": self.one_way,
            "direct_only": self.direct_only,
            "low_cost": self.low_cost,
            "multi_destination": self.multi_destination or len(self.legs) > 2,
            "cabin_class": self.cabin_class,
        }


class MOTFlightSearchResponse(BaseModel):
    flights: List[Dict[str, Any]] = []
    alternatives: List[Dict[str, Any]] = []
    message: Optional[str] = None
    search_id: Optional[str] = None


class MOTAirport(BaseModel):
    iata: str
    name: Optional[str] = None
    country: Optional[str] = None
    is_city: bool = False
    is_train_or_bus: bool = False


# ── quote ────────────────────────────────────────────────────────────────────
class RoomSelection(BaseModel):
    single: int = Field(0, ge=0, le=50)
    double: int = Field(0, ge=0, le=50)
    twin: int = Field(0, ge=0, le=50)


class SelectedAddonIn(BaseModel):
    addon_id: str
    quantity: int = Field(1, ge=1, le=99)
    # PER_PERSON add-ons: which travellers (0-based, in passenger order) take it. When
    # given, the line is priced per selected traveller instead of quantity × every traveller.
    traveller_indexes: Optional[List[int]] = Field(None, max_length=50)


class SelectedHotelIn(BaseModel):
    city: str
    hotel_id: Optional[str] = None
    name: Optional[str] = None
    nights: int = Field(1, ge=1, le=60)
    price_per_night: float = Field(0.0, ge=0.0)
    image_url: Optional[str] = None
    stars: Optional[int] = None
    board: Optional[str] = None


class SelectedFlightIn(BaseModel):
    offer_id: Optional[str] = None
    provider: Optional[str] = None
    total_price: float = Field(0.0, ge=0.0)
    summary: Optional[str] = None           # e.g. "AF · MAD → CDG → FCO → MAD"
    # Stored on the booking so staff see the full itinerary (every leg of a
    # multi-destination flight) and the seat-count fallback can match it.
    airline: Optional[str] = None
    flight_number: Optional[str] = None
    departure_time: Optional[str] = None
    cabin_class: Optional[str] = None
    segments: Optional[List[Dict[str, Any]]] = Field(None, max_length=6)


class MOTQuoteRequest(BaseModel):
    slug: str
    start_date: date
    num_pax: int = Field(1, ge=1, le=50)
    room_selection: Optional[RoomSelection] = None
    wants_pre_night: bool = False
    pre_night_date: Optional[date] = None
    selected_addons: List[SelectedAddonIn] = []
    selected_hotels: List[SelectedHotelIn] = []
    selected_flight: Optional[SelectedFlightIn] = None
    # Who the selected flight was searched for (may be fewer than num_pax, and may
    # include children / infants) — checkout books the GDS seat only when it can
    # match these exactly.
    flight_pax: Optional[MOTFlightPax] = None
    flight_needed: bool = False
    # "own" = customer books their own; "recommended" = picked a live offer through
    # us (€80 + 2.5% fee applies); "arrange" = asked our team to arrange it.
    flight_mode: Optional[str] = Field(None, pattern="^(own|recommended|arrange)$")
    selected_package_id: Optional[str] = None
    duration_adjust_nights: int = Field(0, ge=-60, le=60)
    # "deposit" = pay the deposit now, balance on the schedule; "full" = pay 100% now.
    payment_plan: str = Field("deposit", pattern="^(full|deposit)$")
    discount_code: Optional[str] = None
    promotion_password: Optional[str] = None
    # Optional voluntary "Save Carbon CO2" contribution in the trip currency. Bounds
    # (min/max) are enforced in mot_service._validate_selection with a friendly message.
    co2_offset_amount: Optional[float] = Field(None, ge=0, le=100000, allow_inf_nan=False)


class MOTScheduleRow(BaseModel):
    name: str
    kind: str
    due_date: Optional[date] = None
    amount: float
    currency: str = "EUR"


class MOTQuoteBreakdown(BaseModel):
    currency: str = "EUR"
    land: float = 0.0
    hotels: float = 0.0
    flights: float = 0.0
    flight_fees: float = 0.0        # Flight Service Fee: €80 × each passenger on a flight booked through us
    card_fee: float = 0.0           # card fee: card_fee_percent of the total booking amount (every booking)
    card_fee_percent: float = 0.0
    addons: float = 0.0
    pre_night: float = 0.0
    duration_adjust: float = 0.0    # land delta from extending / reducing the trip
    co2_offset: float = 0.0         # voluntary "Save Carbon CO2" contribution (not discountable)
    discount: float = 0.0
    deposit: float = 0.0
    grand_total: float = 0.0
    due_now: float = 0.0
    pending_balance: float = 0.0


class MOTQuoteResponse(BaseModel):
    quote_id: str
    expires_at: datetime
    breakdown: MOTQuoteBreakdown
    schedule: List[MOTScheduleRow] = []
    warnings: List[str] = []
    discount_code_valid: Optional[bool] = None
    discount_code_message: Optional[str] = None
    promotion_password_valid: Optional[bool] = None
    promotion_password_message: Optional[str] = None


# ── checkout ─────────────────────────────────────────────────────────────────
class PassengerDetail(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(None, max_length=60)
    passport_number: Optional[str] = None
    nationality: Optional[str] = Field(None, max_length=100)
    date_of_birth: Optional[date] = None
    address: Optional[str] = Field(None, max_length=500)
    # Form fields 01/12: structured address (we_travel.mot_booking_passengers).
    address_street: Optional[str] = Field(None, max_length=200)
    address_number: Optional[str] = Field(None, max_length=30)
    address_floor: Optional[str] = Field(None, max_length=60)
    postal_code: Optional[str] = Field(None, max_length=20)
    city: Optional[str] = Field(None, max_length=120)
    province: Optional[str] = Field(None, max_length=120)
    country: Optional[str] = Field(None, max_length=120)


class MOTCheckoutRequest(BaseModel):
    quote_id: str
    buyer_name: str = Field(..., min_length=2, max_length=200)
    buyer_email: EmailStr
    buyer_phone: Optional[str] = Field(None, max_length=60)
    passengers: List[PassengerDetail]
    flight_notes: Optional[str] = None
    flight_mode: Optional[str] = Field(None, pattern="^(own|recommended|arrange)$")
    # "openbank" = Global Payments pay-by-bank (shown under "Bank Transfer");
    # "bank" = manual wire to the IBAN shown on screen.
    payment_method: str = Field("paypal", pattern="^(paypal|bank|openbank)$")
    # Where GP sends the customer back after bank authorisation (openbank only).
    bank_return_url: Optional[str] = Field(None, max_length=1000)
    discount_code: Optional[str] = None
    promotion_password: Optional[str] = None
    language: Optional[str] = Field("en", max_length=16)
    # cf261126 contact-data: the checkout's newsletter checkbox (sent by the
    # trips site, previously ignored). Only True grants marketing consent.
    newsletter_subscribed: Optional[bool] = None
    # Form fields 01/12: consents and invoice details, one mot_bookings column
    # each. Without a billing address the lead traveller's address is used.
    privacy_consent: Optional[bool] = None
    terms_accepted: Optional[bool] = None
    billing_name: Optional[str] = Field(None, max_length=200)
    billing_vat_number: Optional[str] = Field(None, max_length=60)
    billing_street: Optional[str] = Field(None, max_length=200)
    billing_number: Optional[str] = Field(None, max_length=30)
    billing_floor: Optional[str] = Field(None, max_length=60)
    billing_postal_code: Optional[str] = Field(None, max_length=20)
    billing_city: Optional[str] = Field(None, max_length=120)
    billing_province: Optional[str] = Field(None, max_length=120)
    billing_country: Optional[str] = Field(None, max_length=120)

    @field_validator("passengers")
    def _non_empty(cls, v):
        if not v:
            raise ValueError("Passengers list cannot be empty")
        return v


class MOTScheduleOut(BaseModel):
    id: str
    sort_order: int
    name: Optional[str] = None
    kind: str
    due_date: Optional[date] = None
    amount: float
    currency: str = "EUR"
    status: str
    paid_at: Optional[datetime] = None


class MOTCheckoutResponse(BaseModel):
    id: str
    reference: Optional[str] = None
    status: str
    payment_status: str
    currency: str = "EUR"
    grand_total: float
    due_now: float
    pending_balance: float
    client_secret: Optional[str] = None
    payment_intent_id: Optional[str] = None
    paypal_order_id: Optional[str] = None
    bank_transaction_id: Optional[str] = None
    bank_redirect_url: Optional[str] = None
    bank_return_reachable: Optional[bool] = None
    schedule: List[MOTScheduleOut] = []


class MOTRetryPaymentResponse(BaseModel):
    paypal_order_id: str


class MOTBankPaymentRetryRequest(BaseModel):
    bank_return_url: str = Field(..., max_length=1000)


class MOTBankPaymentRetryResponse(BaseModel):
    bank_transaction_id: str
    bank_redirect_url: str
    bank_return_reachable: bool = False


class MOTConfirmPaymentRequest(BaseModel):
    # Optional for the PayPal path — the booking can be found from order_id
    # alone (see confirm_paypal_payment), so the frontend's PayPalButtons
    # onApprove callback doesn't need to keep the booking around in memory
    # across the popup's async round-trip just to send this along.
    booking_id: Optional[str] = None
    payment_intent_id: Optional[str] = None
    order_id: Optional[str] = None


class MOTConfirmPaymentResponse(BaseModel):
    id: str
    reference: Optional[str] = None
    status: str
    payment_status: str
    currency: str = "EUR"
    grand_total: float = 0.0
    due_now: float = 0.0
    paid_amount: float = 0.0
    pending_balance: float = 0.0
    schedule: List[MOTScheduleOut] = []


# ── admin: bookings ──────────────────────────────────────────────────────────
class MOTBookingAdminOut(BaseModel):
    id: str
    reference: Optional[str] = None
    config_id: Optional[str] = None
    trip_title: Optional[str] = None
    trip_slug: Optional[str] = None
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    customer_phone: Optional[str] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    num_pax: int = 1
    currency: str = "EUR"
    land_price: float = 0.0
    hotels_price: float = 0.0
    flights_price: float = 0.0
    addons_price: float = 0.0
    pre_night_price: float = 0.0
    flight_fees_amount: float = 0.0
    deposit_amount: float = 0.0
    discount_amount: float = 0.0
    duration_adjust_nights: int = 0
    duration_adjust_amount: float = 0.0
    co2_offset_amount: float = 0.0
    grand_total: float = 0.0
    due_now: float = 0.0
    paid_amount: float = 0.0
    pending_balance: float = 0.0
    status: str = "DRAFT"
    payment_status: str = "pending"
    approval_status: str = "pending"
    approved_at: Optional[datetime] = None
    admin_note: Optional[str] = None
    payment_plan: str = "deposit"
    auto_charge_enabled: bool = False
    has_saved_card: bool = False
    payment_provider: Optional[str] = None      # "globalpay_openbanking" for pay-by-bank
    payment_reference: Optional[str] = None     # GP transaction id (TRN_...)
    flight_needed: bool = False
    flight_mode: Optional[str] = None
    flight_notes: Optional[str] = None
    selected_package: Optional[Dict[str, Any]] = None
    selected_hotels: List[Dict[str, Any]] = []
    selected_flights: Optional[Dict[str, Any]] = None
    passengers: List[Dict[str, Any]] = []
    room_selection: Optional[Dict[str, Any]] = None
    schedule: List[MOTScheduleOut] = []
    created_at: Optional[datetime] = None
    # Form fields 01/12: checkout fields with their own columns.
    payment_method: Optional[str] = None
    discount_code: Optional[str] = None
    source_language: Optional[str] = None
    billing: Dict[str, Any] = {}
    terms_accepted_at: Optional[datetime] = None
    privacy_consent_at: Optional[datetime] = None
    newsletter_opt_in: Optional[bool] = None
    addon_lines: List[Dict[str, Any]] = []


class MOTBookingListItem(BaseModel):
    id: str
    reference: Optional[str] = None
    trip_title: Optional[str] = None
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    start_date: Optional[datetime] = None
    num_pax: int = 1
    currency: str = "EUR"
    grand_total: float = 0.0
    paid_amount: float = 0.0
    pending_balance: float = 0.0
    status: str = "DRAFT"
    payment_status: str = "pending"
    approval_status: str = "pending"
    created_at: Optional[datetime] = None


class MOTBookingListResponse(BaseModel):
    page: int
    limit: int
    total: int
    items: List[MOTBookingListItem] = []


class MOTBookingApprovalRequest(BaseModel):
    note: Optional[str] = Field(None, max_length=2000)

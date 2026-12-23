from pydantic import BaseModel, EmailStr, Field, field_validator
from typing import List, Optional
from datetime import datetime
from datetime import date as _date
from ..models import ContactStatus, TripStatus, PackageType, UserRole, BookingStatus, TeamMemberRole, ItineraryDocStatus


# ════════════════════════════════════════
#  IDENTITY
# ════════════════════════════════════════
class UserRegister(BaseModel):
    email: EmailStr
    password: str
    full_name: Optional[str] = None


class UserCreate(BaseModel):
    email: EmailStr
    password: str
    full_name: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    country: Optional[str] = None
    job_title: Optional[str] = None
    role: UserRole = UserRole.CUSTOMER
    is_active: bool = True

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class RefreshTokenRequest(BaseModel):
    refresh_token: str

class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"

class UserResponse(BaseModel):
    id: str
    email: str
    full_name: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    country: Optional[str] = None
    job_title: Optional[str] = None
    role: UserRole
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True

class UserUpdate(BaseModel):
    email: Optional[EmailStr] = None
    full_name: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    country: Optional[str] = None
    job_title: Optional[str] = None
    is_active: Optional[bool] = None
    role: Optional[UserRole] = None

class ForgotPasswordRequest(BaseModel):
    email: EmailStr

class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str


# ════════════════════════════════════════
#  CRM
# ════════════════════════════════════════
class ContactBase(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    landline_phone: Optional[str] = None
    status: Optional[ContactStatus] = ContactStatus.LEAD
    source: Optional[str] = None
    company: Optional[str] = None
    job_title: Optional[str] = None
    address: Optional[str] = None
    description: Optional[str] = None
    # Contact profile 23/12
    address_street: Optional[str] = None
    address_number: Optional[str] = None
    address_floor: Optional[str] = None
    postal_code: Optional[str] = None
    city: Optional[str] = None
    province: Optional[str] = None
    country: Optional[str] = None
    nationality: Optional[str] = None
    date_of_birth: Optional[_date] = None
    passport_number: Optional[str] = None
    vat_number: Optional[str] = None
    preferred_language: Optional[str] = None
    dietary_requirements: Optional[str] = None
    interests: Optional[List[str]] = None
    emergency_contact_name: Optional[str] = None
    emergency_contact_phone: Optional[str] = None
    emergency_contact_relationship: Optional[str] = None

class ContactCreate(ContactBase):
    first_name: str
    last_name: str
    email: EmailStr

class ContactUpdate(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    landline_phone: Optional[str] = None
    status: Optional[ContactStatus] = None
    source: Optional[str] = None
    company: Optional[str] = None
    job_title: Optional[str] = None
    address: Optional[str] = None
    description: Optional[str] = None
    # Contact profile 23/12
    address_street: Optional[str] = None
    address_number: Optional[str] = None
    address_floor: Optional[str] = None
    postal_code: Optional[str] = None
    city: Optional[str] = None
    province: Optional[str] = None
    country: Optional[str] = None
    nationality: Optional[str] = None
    date_of_birth: Optional[_date] = None
    passport_number: Optional[str] = None
    vat_number: Optional[str] = None
    preferred_language: Optional[str] = None
    dietary_requirements: Optional[str] = None
    interests: Optional[List[str]] = None
    emergency_contact_name: Optional[str] = None
    emergency_contact_phone: Optional[str] = None
    emergency_contact_relationship: Optional[str] = None

class ContactResponse(ContactBase):
    id: str
    crm_contact_id: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None
    trips_count: int = 0
    total_booked: float = 0.0
    last_booked_at: Optional[datetime] = None
    # Trips linked to the contact: booked ones + those on its opportunities
    # (powers the Contacts "Trips" filter).
    trip_ids: List[str] = []

    class Config:
        from_attributes = True


class ContactRelativeIn(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    relationship: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    date_of_birth: Optional[_date] = None
    is_emergency_contact: bool = False
    notes: Optional[str] = None


class ContactRelativeOut(ContactRelativeIn):
    id: str
    contact_id: str


class ContactPastTripIn(BaseModel):
    trip_name: str
    destination: Optional[str] = None
    trip_date: Optional[_date] = None
    year: Optional[int] = None
    notes: Optional[str] = None


class ContactPastTripOut(ContactPastTripIn):
    id: str
    contact_id: str
    source: str = "manual"  # "manual" (registered by staff) | "booking" (read from bookings)

    class Config:
        from_attributes = True


class StaffUserResponse(BaseModel):
    id: str
    email: Optional[str] = None
    name: str
    role: Optional[str] = None


class PipelineStageBase(BaseModel):
    name: str
    description: Optional[str] = None
    color_code: Optional[str] = None
    order_index: Optional[int] = 0

class PipelineStageCreate(BaseModel):
    name: str
    description: Optional[str] = None
    color_code: Optional[str] = None
    order_index: Optional[int] = None

class PipelineStageUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    color_code: Optional[str] = None
    order_index: Optional[int] = None

class PipelineStageReorder(BaseModel):
    ids: List[str]

class PipelineStageResponse(PipelineStageBase):
    id: str
    opportunity_count: Optional[int] = None

    class Config:
        from_attributes = True


class OpportunityBase(BaseModel):
    title: str
    contact_id: str
    stage_id: str
    source: Optional[str] = None
    value: Optional[float] = None

class OpportunityCreate(BaseModel):
    title: str
    contact_id: str
    stage_id: Optional[str] = None
    source: Optional[str] = None
    value: Optional[float] = None
    assigned_to: Optional[str] = None
    # Optional trip to link straight away, and a first note.
    trip_id: Optional[str] = None
    note: Optional[str] = None

class OpportunityUpdate(BaseModel):
    title: Optional[str] = None
    stage_id: Optional[str] = None
    source: Optional[str] = None
    value: Optional[float] = None
    assigned_to: Optional[str] = None

class OpportunityFromInquiry(BaseModel):
    email: EmailStr
    name: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    title: Optional[str] = None
    source: Optional[str] = None
    message: Optional[str] = None
    inquiry_id: Optional[str] = None

class ContactTripLink(BaseModel):
    # Link the trip through this existing opportunity, or (when omitted)
    # through a new one called `title` (default "<trip> – <contact>").
    opportunity_id: Optional[str] = None
    title: Optional[str] = None

class TripBriefResponse(BaseModel):
    id: str
    title: Optional[str] = None
    destination: Optional[str] = None
    cover_image: Optional[str] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    status: Optional[str] = None
    # Contact → trips: "booked" or "opportunity" (+ which one), when relevant.
    relation: Optional[str] = None
    opportunity_id: Optional[str] = None
    opportunity_title: Optional[str] = None
    booking_id: Optional[str] = None
    booking_status: Optional[str] = None

    class Config:
        from_attributes = True


class OpportunityResponse(OpportunityBase):
    id: str
    last_activity_at: datetime
    created_at: datetime
    updated_at: Optional[datetime] = None
    contact: Optional[ContactResponse] = None
    stage: Optional[PipelineStageResponse] = None
    email: Optional[str] = None
    trips: List[TripBriefResponse] = []
    assigned_to: Optional[str] = None
    assigned_to_name: Optional[str] = None
    contact_name: Optional[str] = None

    class Config:
        from_attributes = True


class NoteCreate(BaseModel):
    body: str
    opportunity_id: Optional[str] = None

class NoteResponse(BaseModel):
    id: str
    contact_id: str
    body: str
    created_by: Optional[str] = None
    author_name: Optional[str] = None
    opportunity_id: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class CRMTaskCreate(BaseModel):
    title: str
    due_date: Optional[datetime] = None
    assigned_to: Optional[str] = None
    opportunity_id: Optional[str] = None

class CRMTaskUpdate(BaseModel):
    title: Optional[str] = None
    due_date: Optional[datetime] = None
    assigned_to: Optional[str] = None
    completed: Optional[bool] = None
    opportunity_id: Optional[str] = None

class CRMTaskResponse(BaseModel):
    id: str
    contact_id: str
    title: str
    due_date: Optional[datetime] = None
    # Calendar day of the due date ("YYYY-MM-DD", UTC) — what the UI shows.
    due_on: Optional[str] = None
    completed: bool
    completed_at: Optional[datetime] = None
    assigned_to: Optional[str] = None
    assigned_to_name: Optional[str] = None
    opportunity_id: Optional[str] = None
    opportunity_title: Optional[str] = None
    contact_name: Optional[str] = None
    contact_email: Optional[str] = None
    created_by: Optional[str] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class ActivityLogResponse(BaseModel):
    id: str
    contact_id: str
    type: str
    description: str
    opportunity_id: Optional[str] = None
    user_id: Optional[str] = None
    user_name: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class CRMEmailMessageResponse(BaseModel):
    id: str
    provider: str
    direction: str
    thread_id: Optional[str] = None
    contact_id: Optional[str] = None
    opportunity_id: Optional[str] = None
    from_address: Optional[str] = None
    to_addresses: Optional[str] = None
    cc_addresses: Optional[str] = None
    subject: Optional[str] = None
    snippet: Optional[str] = None
    body_text: Optional[str] = None
    body_html: Optional[str] = None
    sent_at: Optional[datetime] = None
    is_read: bool = True
    owner_user_id: Optional[str] = None
    owner_name: Optional[str] = None

    class Config:
        from_attributes = True


class CRMEmailSendRequest(BaseModel):
    subject: str
    body: str
    opportunity_id: Optional[str] = None
    # CRMEmailMessage.id being answered (keeps the provider thread).
    reply_to_id: Optional[str] = None


# ════════════════════════════════════════
#  CATALOGUE
# ════════════════════════════════════════
class DestinationCreate(BaseModel):
    name: str
    country: str
    region: Optional[str] = None
    description: Optional[str] = None
    cover_image: Optional[str] = None
    is_featured: Optional[bool] = False
    destination_type: Optional[str] = "tours"

class DestinationUpdate(BaseModel):
    name: Optional[str] = None
    country: Optional[str] = None
    region: Optional[str] = None
    description: Optional[str] = None
    cover_image: Optional[str] = None
    is_featured: Optional[bool] = None
    destination_type: Optional[str] = None

class DestinationResponse(DestinationCreate):
    id: str
    slug: Optional[str] = None

    class Config:
        from_attributes = True


class ResourceBase(BaseModel):
    trip_id: Optional[str] = None
    resource_type: Optional[str] = "accommodation"
    name: str
    quantity: Optional[int] = 1
    capacity: Optional[int] = None
    shareable: Optional[bool] = False

class ResourceCreate(ResourceBase):
    pass

class ResourceUpdate(BaseModel):
    trip_id: Optional[str] = None
    resource_type: Optional[str] = None
    name: Optional[str] = None
    quantity: Optional[int] = None
    capacity: Optional[int] = None
    shareable: Optional[bool] = None

class ResourceResponse(ResourceBase):
    id: str
    created_at: datetime

    class Config:
        from_attributes = True


class TripPackageBase(BaseModel):
    name: Optional[str] = "Package"
    price: Optional[float] = 0.0
    type: Optional[PackageType] = PackageType.SHARED
    min_pax: Optional[int] = None
    max_pax: Optional[int] = None
    description: Optional[str] = None
    currency: Optional[str] = "USD"
    deposit_amount: Optional[float] = None
    installment_count: Optional[int] = None

class TripPackageCreate(TripPackageBase):
    pass

class TripPackageUpdate(BaseModel):
    name: Optional[str] = None
    price: Optional[float] = None
    type: Optional[PackageType] = None
    min_pax: Optional[int] = None
    max_pax: Optional[int] = None
    description: Optional[str] = None
    currency: Optional[str] = None
    deposit_amount: Optional[float] = None
    installment_count: Optional[int] = None

class TripPackageResponse(TripPackageBase):
    id: str
    trip_id: str

    class Config:
        from_attributes = True


def _task_options_list(value):
    """Task options arrive as a list and are stored as a JSON string."""
    if value is None or isinstance(value, list):
        return value
    try:
        import json as _json
        parsed = _json.loads(value)
        return parsed if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return [o.strip() for o in str(value).split(",") if o.strip()]


class ParticipantTaskBase(BaseModel):
    title: Optional[str] = ""
    description: Optional[str] = None
    is_mandatory: Optional[bool] = False
    stage: Optional[str] = "registration"
    # What the participant fills in on the "My trip tasks" page (client 02/11 #4).
    task_type: Optional[str] = "text"   # text | textarea | file | checkbox | select | date
    options: Optional[List[str]] = None  # choices for "select"
    # Position inside the stage (admin drag & drop, platform tests 25/11 #2.1).
    sort_order: Optional[int] = None

    @field_validator("options", mode="before")
    @classmethod
    def _options(cls, v):
        return _task_options_list(v)

class ParticipantTaskCreate(ParticipantTaskBase):
    pass

class ParticipantTaskReorder(BaseModel):
    """PUT /trips/{id}/tasks/reorder — `ids` in their new order. With `stage`,
    the listed tasks are also moved to that stage (drag between stages)."""
    ids: List[str]
    stage: Optional[str] = None

class ParticipantTaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    is_mandatory: Optional[bool] = None
    stage: Optional[str] = None
    task_type: Optional[str] = None
    options: Optional[List[str]] = None
    sort_order: Optional[int] = None

    @field_validator("options", mode="before")
    @classmethod
    def _options(cls, v):
        return _task_options_list(v)

class ParticipantTaskResponse(ParticipantTaskBase):
    id: str
    trip_id: str

    class Config:
        from_attributes = True


class TripBase(BaseModel):
    title: Optional[str] = None
    destination: Optional[str] = None
    destination_id: Optional[str] = None
    description: Optional[str] = None
    duration_days: Optional[int] = None
    min_pax: Optional[int] = None
    max_pax: Optional[int] = None
    cover_image: Optional[str] = None
    includes: Optional[str] = None
    excludes: Optional[str] = None
    category: Optional[str] = None
    slug: Optional[str] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    status: Optional[TripStatus] = TripStatus.DRAFT
    trip_metadata: Optional[str] = None
    customizable: Optional[bool] = False
    duration: Optional[str] = None
    waitlist_enabled: Optional[bool] = False

class TripCreate(TripBase):
    # Trip ID typed in the wizard (platform tests 25/11 #1.4): free text, must
    # be unique; empty → generated ("TRIP 000123").
    trip_ref: Optional[str] = None

class TripUpdate(BaseModel):
    title: Optional[str] = None
    destination: Optional[str] = None
    destination_id: Optional[str] = None
    description: Optional[str] = None
    duration_days: Optional[int] = None
    min_pax: Optional[int] = None
    max_pax: Optional[int] = None
    cover_image: Optional[str] = None
    includes: Optional[str] = None
    excludes: Optional[str] = None
    category: Optional[str] = None
    slug: Optional[str] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    status: Optional[TripStatus] = None
    trip_metadata: Optional[str] = None
    customizable: Optional[bool] = None
    duration: Optional[str] = None
    waitlist_enabled: Optional[bool] = None
    trip_ref: Optional[str] = None

class TripResponse(TripBase):
    id: str
    trip_ref: Optional[str] = None
    # "catalogue" | "open" | "past" — crud.trip_type_of, the one rule shared by
    # the admin tabs and the trips site (platform tests 25/11 #1.1).
    trip_type: Optional[str] = None
    translations_ready: Optional[bool] = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    packages: List[TripPackageResponse] = []
    tasks: List[ParticipantTaskResponse] = []

    class Config:
        from_attributes = True


class TourCreate(BaseModel):
    trip_id: str
    departure_date: datetime
    return_date: datetime
    available_slots: int
    status: Optional[str] = "scheduled"
    guide_id: Optional[str] = None

class TourUpdate(BaseModel):
    departure_date: Optional[datetime] = None
    return_date: Optional[datetime] = None
    available_slots: Optional[int] = None
    status: Optional[str] = None
    guide_id: Optional[str] = None

class TourResponse(BaseModel):
    id: str
    trip_id: Optional[str] = None
    departure_date: Optional[datetime] = None
    return_date: Optional[datetime] = None
    status: Optional[str] = "scheduled"
    available_slots: Optional[int] = None
    booked_slots: Optional[int] = 0
    guide_id: Optional[str] = None
    # Denormalized from the parent Trip, populated by list_tours() only —
    # lets the dashboard show a real title/destination for a Tour departure
    # instead of inventing placeholder text.
    trip_title: Optional[str] = None
    trip_destination: Optional[str] = None

    class Config:
        from_attributes = True


class CalendarEventCreate(BaseModel):
    trip_id: Optional[str] = None
    departure_date: datetime
    return_date: datetime
    available_slots: Optional[int] = None
    status: Optional[str] = "scheduled"

class CalendarEventResponse(BaseModel):
    id: str
    trip_id: Optional[str] = None
    departure_date: Optional[datetime] = None
    return_date: Optional[datetime] = None
    status: Optional[str] = "scheduled"
    available_slots: Optional[int] = None
    booked_slots: Optional[int] = 0

    class Config:
        from_attributes = True


class LibraryBlockCreate(BaseModel):
    name: str
    block_type: str = "custom"
    content: Optional[str] = None

class LibraryBlockUpdate(BaseModel):
    name: Optional[str] = None
    block_type: Optional[str] = None
    content: Optional[str] = None

class LibraryBlockResponse(BaseModel):
    id: str
    name: str
    block_type: str
    content: Optional[str] = None
    owner_id: Optional[str] = None
    owner_name: Optional[str] = None
    owner_initial: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class ItineraryDocCreate(BaseModel):
    name: str = "Untitled Itinerary"
    customer_name: Optional[str] = None
    status: ItineraryDocStatus = ItineraryDocStatus.DRAFT
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    description: Optional[str] = None
    customer_email: Optional[str] = None
    category: str = "itinerary"
    trip_id: Optional[str] = None
    currency: Optional[str] = "EUR"
    feedback_data: Optional[str] = None

class ItineraryDocUpdate(BaseModel):
    name: Optional[str] = None
    customer_name: Optional[str] = None
    status: Optional[ItineraryDocStatus] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    description: Optional[str] = None
    customer_email: Optional[str] = None
    category: Optional[str] = None
    trip_id: Optional[str] = None
    currency: Optional[str] = None
    feedback_data: Optional[str] = None

class ItineraryDocResponse(BaseModel):
    id: str
    name: str
    customer_name: Optional[str] = None
    status: str
    owner_id: Optional[str] = None
    owner_name: Optional[str] = None
    owner_initial: Optional[str] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    description: Optional[str] = None
    customer_email: Optional[str] = None
    category: str
    trip_id: Optional[str] = None
    currency: Optional[str] = "EUR"
    feedback_data: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class ItineraryCreate(BaseModel):
    day_number: int
    title: str
    description: Optional[str] = None
    overnight_city: Optional[str] = None

class ItineraryReorder(BaseModel):
    """PUT /trips/{id}/itinerary/reorder — every day id of the trip, in the new order."""
    ids: List[str]

class ItineraryUpdate(BaseModel):
    day_number: Optional[int] = None
    title: Optional[str] = None
    description: Optional[str] = None
    overnight_city: Optional[str] = None

class ItineraryResponse(ItineraryCreate):
    id: str
    trip_id: str

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  COMMERCE
# ════════════════════════════════════════
class BookingCreate(BaseModel):
    tour_id: str
    total_price: float
    notes: Optional[str] = None
    discount_code: Optional[str] = None
    package_id: Optional[str] = None

class BookingStatusUpdate(BaseModel):
    status: BookingStatus

class UserBriefResponse(BaseModel):
    id: str
    full_name: Optional[str] = None
    email: Optional[str] = None

    class Config:
        from_attributes = True

class BookingResponse(BaseModel):
    id: str
    tour_id: Optional[str] = None
    customer_id: Optional[str] = None
    status: BookingStatus
    total_price: float
    deposit_paid: float
    balance_due: float
    notes: Optional[str] = None
    discount_id: Optional[str] = None
    package_id: Optional[str] = None
    # Client feedback 26/11: balance due date (departure − booking.balanceDueDays,
    # never before the booking date) and the number of travellers booked.
    balance_due_date: Optional[_date] = None
    pax_count: Optional[int] = None
    # Form fields 01/12: what the customer entered on the booking / payment form.
    departure_date: Optional[_date] = None
    tour_schedule: Optional[str] = None
    start_time: Optional[str] = None
    tour_duration: Optional[str] = None
    payment_amount_type: Optional[str] = None
    payment_method: Optional[str] = None
    contact_first_name: Optional[str] = None
    contact_last_name: Optional[str] = None
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    contact_country: Optional[str] = None
    customer_comments: Optional[str] = None
    billing_name: Optional[str] = None
    billing_vat_number: Optional[str] = None
    billing_street: Optional[str] = None
    billing_number: Optional[str] = None
    billing_floor: Optional[str] = None
    billing_postal_code: Optional[str] = None
    billing_city: Optional[str] = None
    billing_province: Optional[str] = None
    billing_country: Optional[str] = None
    terms_accepted_at: Optional[datetime] = None
    privacy_consent_at: Optional[datetime] = None
    newsletter_opt_in: Optional[bool] = None
    addon_lines: List["BookingAddonResponse"] = []
    created_at: datetime
    # Denormalized — populated by trip-scoped/detail endpoints only.
    package_name: Optional[str] = None
    customer: Optional[UserBriefResponse] = None

    class Config:
        from_attributes = True


class BookingAddonResponse(BaseModel):
    id: str
    name: str
    quantity: Optional[int] = None
    unit_price: Optional[float] = None
    line_total: Optional[float] = None

    class Config:
        from_attributes = True


BookingResponse.model_rebuild()


class BookingParticipantCreate(BaseModel):
    first_name: str
    last_name: str
    passport_number: Optional[str] = None
    dob: Optional[datetime] = None
    nationality: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    addons: List[str] = []
    insurance: Optional[dict] = None
    esim: Optional[dict] = None
    dietary: Optional[str] = None
    # Form fields 01/12: the public booking form's traveller fields.
    vat_number: Optional[str] = Field(default=None, max_length=60)
    address_street: Optional[str] = Field(default=None, max_length=200)
    address_number: Optional[str] = Field(default=None, max_length=30)
    address_floor: Optional[str] = Field(default=None, max_length=60)
    postal_code: Optional[str] = Field(default=None, max_length=20)
    city: Optional[str] = Field(default=None, max_length=120)
    province: Optional[str] = Field(default=None, max_length=120)
    country: Optional[str] = Field(default=None, max_length=120)
    preferred_language: Optional[str] = Field(default=None, max_length=60)
    notes: Optional[str] = Field(default=None, max_length=4000)
    is_lead: Optional[bool] = None

class BookingParticipantResponse(BookingParticipantCreate):
    id: str
    booking_id: str
    # Denormalized — populated by trip-scoped endpoints only.
    booking_status: Optional[BookingStatus] = None
    customer_email: Optional[str] = None
    package_name: Optional[str] = None
    payment_status_summary: Optional[str] = None

    class Config:
        from_attributes = True


class TripSummaryResponse(BaseModel):
    id: str
    title: Optional[str] = None
    destination: Optional[str] = None
    cover_image: Optional[str] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    status: Optional[str] = None
    participant_count: int = 0
    booking_count: int = 0
    bookings_by_status: dict = {}
    expected_amount: float = 0.0
    amount_paid: float = 0.0
    amount_pending: float = 0.0


class PaymentManualCreate(BaseModel):
    amount: float
    currency: str = "USD"
    method: str
    status: str = "completed"
    provider_ref: Optional[str] = None
    customer_email: Optional[str] = None
    # Offline payment (bank transfer, cash…) for a booking: updates the booking's
    # deposit and unlocks its participant-task stages (platform tests 25/11 §3.2).
    booking_id: Optional[str] = None
    customer_name: Optional[str] = None

class PaymentResponse(BaseModel):
    id: str
    booking_id: Optional[str] = None
    amount: float
    currency: str
    method: str
    status: str
    provider_ref: Optional[str] = None
    stripe_payment_intent_id: Optional[str] = None
    stripe_checkout_session_id: Optional[str] = None
    receipt_url: Optional[str] = None
    refund_status: Optional[str] = "none"
    refunded_amount: Optional[float] = 0.0
    idempotency_key: Optional[str] = None
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    created_at: datetime
    # When the money was received (NULL while pending/failed) and, for
    # payment-link payments, the link it came from (client feedback 26/11).
    paid_at: Optional[datetime] = None
    payment_link_id: Optional[str] = None

    class Config:
        from_attributes = True


class PaymentAdminResponse(PaymentResponse):
    """PaymentResponse plus the booking/trip/customer data the admin Payments page shows.
    Everything here is read from the stored booking — nothing is derived from mock values."""
    booking_kind: Optional[str] = None          # "trip" | "tour" (from the trip's tripType metadata)
    booking_language: Optional[str] = None      # site language the booking was made from, e.g. "es"
    booking_status: Optional[str] = None
    booking_date: Optional[datetime] = None
    trip_title: Optional[str] = None
    trip_slug: Optional[str] = None
    trip_destination: Optional[str] = None
    trip_ref: Optional[str] = None
    departure_date: Optional[datetime] = None
    return_date: Optional[datetime] = None
    travelers: Optional[int] = None
    customer_phone: Optional[str] = None
    balance_due_date: Optional[_date] = None   # booking's balance due date
    pax_count: Optional[int] = None            # booking's requested traveller count


class PaymentDetailResponse(PaymentAdminResponse):
    package_name: Optional[str] = None
    package_price: Optional[float] = None
    discount_code: Optional[str] = None
    discount_type: Optional[str] = None
    discount_value: Optional[float] = None
    total_price: Optional[float] = None
    balance_due: Optional[float] = None
    amount_paid: Optional[float] = None
    total_refunded: Optional[float] = None
    invoice_number: Optional[str] = None
    booking_notes: Optional[str] = None
    participants: List[dict] = []
    booking_payments: List[dict] = []
    refunds: List[dict] = []


class RefundResponse(BaseModel):
    id: str
    payment_id: str
    amount: float
    reason: Optional[str] = None
    status: str

    class Config:
        from_attributes = True


class PaymentLinkCreate(BaseModel):
    client_name: str
    client_email: str
    client_phone: Optional[str] = None
    tour_reference: Optional[str] = None
    description: Optional[str] = None
    amount: float
    currency: str = "EUR"
    expires_in_hours: Optional[int] = 72
    expires_at: Optional[datetime] = None
    # Optional booking the link collects money for (we_travel.bookings.id).
    booking_id: Optional[str] = None


class PaymentLinkResponse(BaseModel):
    id: str
    token: str
    client_name: str
    client_email: str
    client_phone: Optional[str] = None
    tour_reference: Optional[str] = None
    description: Optional[str] = None
    amount: float
    currency: str
    status: str
    expires_at: datetime
    paid_at: Optional[datetime] = None
    payment_method: Optional[str] = None
    provider_ref: Optional[str] = None
    payment_url: Optional[str] = None
    booking_id: Optional[str] = None
    payment_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class PaymentLinkPublicResponse(BaseModel):
    token: str
    client_name: str
    client_email: str
    tour_reference: Optional[str] = None
    description: Optional[str] = None
    amount: float
    currency: str
    status: str
    expires_at: datetime
    paid_at: Optional[datetime] = None
    provider_ref: Optional[str] = None

    class Config:
        from_attributes = True


class PaymentLinkConfirmRequest(BaseModel):
    payment_method: str = "card"
    provider_ref: str
    raw_metadata: Optional[str] = None


class InvoiceResponse(BaseModel):
    id: str
    booking_id: str
    number: str
    pdf_url: Optional[str] = None
    issued_at: datetime

    class Config:
        from_attributes = True


class DiscountCreate(BaseModel):
    code: str
    type: str  # "percent" | "amount"
    value: float
    max_uses: Optional[int] = None  # None/omitted = unlimited
    expires_at: Optional[datetime] = None
    trip_id: Optional[str] = None  # None = global; set = trip-specific
    validity_type: str = "always"  # "always" | "dates" | "trip_start"
    valid_from: Optional[datetime] = None
    valid_before_days_from_trip_start: Optional[int] = None
    category: Optional[str] = "discount"  # "discount" | "promotion_password"
    description: Optional[str] = None

class DiscountUpdate(BaseModel):
    type: Optional[str] = None
    value: Optional[float] = None
    max_uses: Optional[int] = None
    expires_at: Optional[datetime] = None
    validity_type: Optional[str] = None
    valid_from: Optional[datetime] = None
    valid_before_days_from_trip_start: Optional[int] = None
    category: Optional[str] = None
    description: Optional[str] = None

class DiscountValidate(BaseModel):
    code: str
    trip_id: Optional[str] = None

class DiscountResponse(BaseModel):
    id: str
    code: str
    type: str
    value: float
    max_uses: Optional[int] = None
    used_count: int
    expires_at: Optional[datetime] = None
    trip_id: Optional[str] = None
    validity_type: Optional[str] = "always"
    valid_from: Optional[datetime] = None
    valid_before_days_from_trip_start: Optional[int] = None
    category: Optional[str] = "discount"
    description: Optional[str] = None

    class Config:
        from_attributes = True


class StripeIntentRequest(BaseModel):
    booking_id: str
    amount: float
    currency: str = "usd"
    idempotency_key: Optional[str] = None
    customer_email: Optional[str] = None

class StripeRefundRequest(BaseModel):
    payment_id: str
    amount: float
    reason: Optional[str] = None
    idempotency_key: Optional[str] = None

class PayPalOrderRequest(BaseModel):
    booking_id: str
    amount: float
    currency: str = "USD"

class PayPalCaptureRequest(BaseModel):
    order_id: str

class PayPalRefundRequest(BaseModel):
    payment_id: str
    amount: float
    reason: Optional[str] = None


# ── Submodule Admin Schemas ──
class BalanceResponse(BaseModel):
    total_balance: float
    available_balance: float
    pending_balance: float

class BusinessPaymentResponse(BaseModel):
    booking_id: Optional[str] = None
    payment_id: str
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    amount: float
    currency: str
    status: str
    payment_method: str
    transaction_date: datetime
    stripe_payment_intent_id: Optional[str] = None
    receipt_url: Optional[str] = None
    refund_status: Optional[str] = "none"
    paid_at: Optional[datetime] = None

class SupplierPaymentCreate(BaseModel):
    supplier_id: str
    booking_id: Optional[str] = None
    amount_payable: float
    currency: str = "USD"

class SupplierPaymentResponse(BaseModel):
    id: str
    supplier_id: str
    booking_id: Optional[str] = None
    supplier_name: Optional[str] = None
    amount_payable: float
    currency: str
    payment_status: str
    settlement_status: str
    created_at: datetime
    settled_at: Optional[datetime] = None

    class Config:
        from_attributes = True

class PayoutAccountCreate(BaseModel):
    user_id: Optional[str] = None
    account_name: Optional[str] = None
    account_type: str = "express"
    country: str = "US"
    currency: str = "USD"

class PayoutAccountResponse(BaseModel):
    id: str
    user_id: Optional[str] = None
    stripe_account_id: Optional[str] = None
    account_name: Optional[str] = None
    account_type: str
    country: str
    currency: str
    is_active: bool
    details_submitted: bool
    payouts_enabled: bool
    created_at: datetime

    class Config:
        from_attributes = True

class PayoutCreate(BaseModel):
    payout_account_id: str
    amount: float
    currency: str = "USD"

class PayoutResponse(BaseModel):
    id: str
    payout_account_id: Optional[str] = None
    amount: float
    currency: str
    stripe_payout_id: Optional[str] = None
    transfer_status: str
    arrival_date: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True

class VirtualCardCreate(BaseModel):
    card_holder_name: str
    spend_limit: float = 1000.0
    currency: str = "USD"

class VirtualCardResponse(BaseModel):
    id: str
    user_id: Optional[str] = None
    card_holder_name: str
    last4: str
    brand: str
    exp_month: int
    exp_year: int
    status: str
    spend_limit: float
    spent_amount: float
    currency: str
    created_at: datetime

    class Config:
        from_attributes = True



# ════════════════════════════════════════
#  OPERATIONS
# ════════════════════════════════════════
class GuideCreate(BaseModel):
    user_id: str
    bio: Optional[str] = None
    languages: Optional[str] = None
    specializations: Optional[str] = None

class GuideResponse(BaseModel):
    id: str
    user_id: str
    bio: Optional[str] = None
    languages: Optional[str] = None
    specializations: Optional[str] = None
    rating: float

    class Config:
        from_attributes = True


class AssignGuideRequest(BaseModel):
    guide_id: str

class AssignmentStatusUpdate(BaseModel):
    status: str

class GuideAssignmentResponse(BaseModel):
    id: str
    guide_id: str
    tour_id: str
    status: str
    confirmed_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class SupplierCreate(BaseModel):
    name: Optional[str] = "Unnamed Supplier"
    type: Optional[str] = "General"
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    country: Optional[str] = None

class SupplierResponse(SupplierCreate):
    id: str

    class Config:
        from_attributes = True


class SupplierServiceCreate(BaseModel):
    name: str
    description: Optional[str] = None
    unit_price: float
    currency: str = "USD"

class SupplierServiceResponse(SupplierServiceCreate):
    id: str
    supplier_id: str

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  CONTENT
# ════════════════════════════════════════
class BlogPostCreate(BaseModel):
    title: str
    slug: str
    body: str
    excerpt: Optional[str] = None
    cover_image: Optional[str] = None
    categories: Optional[str] = None
    is_published: Optional[bool] = False
    tags: Optional[str] = None
    cities: Optional[str] = None
    author_name: Optional[str] = None

class BlogPostUpdate(BaseModel):
    title: Optional[str] = None
    slug: Optional[str] = None
    body: Optional[str] = None
    excerpt: Optional[str] = None
    cover_image: Optional[str] = None
    categories: Optional[str] = None
    is_published: Optional[bool] = None
    tags: Optional[str] = None
    cities: Optional[str] = None
    author_name: Optional[str] = None

class BlogPostResponse(BlogPostCreate):
    # Required on create, but an imported row with a NULL title/slug/body must
    # not 500 the whole /cms/posts list: served as "" instead (audit 30/11).
    title: Optional[str] = ""
    slug: Optional[str] = ""
    body: Optional[str] = ""
    is_published: Optional[bool] = False
    id: str
    wp_post_id: Optional[int] = None
    author_id: Optional[str] = None
    published_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @field_validator("title", "slug", "body", mode="before")
    @classmethod
    def _null_text_to_empty(cls, v):
        return "" if v is None else v

    @field_validator("is_published", mode="before")
    @classmethod
    def _null_flag_to_false(cls, v):
        return False if v is None else v

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  AI
# ════════════════════════════════════════
class ChatRequest(BaseModel):
    message: str
    conversation_id: Optional[str] = None

class ChatResponse(BaseModel):
    conversation_id: str
    reply: str

class AIMessageResponse(BaseModel):
    id: str
    conversation_id: str
    role: str
    content: str
    created_at: datetime

    class Config:
        from_attributes = True

class AIConversationResponse(BaseModel):
    id: str
    user_id: str
    context: Optional[str] = None
    created_at: datetime
    messages: List[AIMessageResponse] = []

    class Config:
        from_attributes = True

class KnowledgeDocCreate(BaseModel):
    title: str
    content: str
    source: Optional[str] = None

class KnowledgeDocResponse(KnowledgeDocCreate):
    id: str
    created_at: datetime

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  ANALYTICS
# ════════════════════════════════════════
class DashboardStats(BaseModel):
    total_bookings: int
    confirmed_bookings: int
    pending_bookings: int
    cancelled_bookings: int
    completed_bookings: int
    scheduled_bookings: int
    total_revenue: float
    total_revenue_eur: float
    total_contacts: int
    total_tours: int
    total_trips: int
    active_trips: int
    total_destinations: int
    trip_destinations: int
    tour_destinations: int
    trip_bookings: int
    tour_bookings: int

class RevenueMonthPoint(BaseModel):
    month: str
    label: str
    total: float

class RevenueStats(BaseModel):
    period: str
    total: float
    stripe_total: float
    paypal_total: float
    payment_count: int
    total_eur: float
    daily_eur: float
    monthly_eur: float
    yearly_eur: float
    monthly_series: List[RevenueMonthPoint] = []

class BookingStats(BaseModel):
    total: int
    confirmed: int
    pending: int
    cancelled: int
    completed: int


# ════════════════════════════════════════
#  FILE UPLOAD
# ════════════════════════════════════════
class FileUploadResponse(BaseModel):
    filename: str
    url: str
    size: int


# ════════════════════════════════════════
#  ACCOUNT — TEAM MEMBERS
# ════════════════════════════════════════
class TeamMemberCreate(BaseModel):
    email: EmailStr
    full_name: str
    role: Optional[TeamMemberRole] = TeamMemberRole.VIEWER
    permissions: Optional[str] = None

class TeamMemberUpdate(BaseModel):
    full_name: Optional[str] = None
    role: Optional[TeamMemberRole] = None
    permissions: Optional[str] = None
    is_active: Optional[bool] = None

class TeamMemberResponse(BaseModel):
    id: str
    owner_id: str
    email: str
    full_name: str
    role: TeamMemberRole
    permissions: Optional[str] = None
    is_active: bool
    invited_at: datetime
    created_at: datetime

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  ACCOUNT — REVIEWS
# ════════════════════════════════════════
class TripReviewCreate(BaseModel):
    trip_id: str
    booking_id: Optional[str] = None
    rating: float
    title: Optional[str] = None
    body: str

class TripReviewReply(BaseModel):
    reply: str

class TripReviewUpdate(BaseModel):
    rating: Optional[float] = None
    title: Optional[str] = None
    body: Optional[str] = None

class TripReviewResponse(BaseModel):
    id: str
    trip_id: str
    booking_id: Optional[str] = None
    reviewer_id: str
    rating: float
    title: Optional[str] = None
    body: str
    is_featured: bool
    reply: Optional[str] = None
    replied_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  ACCOUNT — REFERENCES
# ════════════════════════════════════════
class ReferenceCreate(BaseModel):
    to_user_id: str
    body: str
    rating: Optional[float] = None

class ReferenceUpdate(BaseModel):
    body: Optional[str] = None
    rating: Optional[float] = None

class ReferenceResponse(BaseModel):
    id: str
    from_user_id: str
    to_user_id: str
    body: str
    rating: Optional[float] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  ACCOUNT — PAYMENT METHODS
# ════════════════════════════════════════
class PaymentMethodCreate(BaseModel):
    type: str
    provider: str
    provider_id: str
    last4: Optional[str] = None
    brand: Optional[str] = None
    exp_month: Optional[int] = None
    exp_year: Optional[int] = None
    bank_name: Optional[str] = None

class PaymentMethodResponse(BaseModel):
    id: str
    user_id: str
    type: str
    provider: str
    provider_id: str
    last4: Optional[str] = None
    brand: Optional[str] = None
    exp_month: Optional[int] = None
    exp_year: Optional[int] = None
    bank_name: Optional[str] = None
    is_default: bool
    created_at: datetime

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  ACCOUNT — PARTNER HUB
# ════════════════════════════════════════
class PartnerHubUpdate(BaseModel):
    is_visible: Optional[bool] = None
    business_name: Optional[str] = None
    business_description: Optional[str] = None
    travel_types: Optional[str] = None
    countries: Optional[str] = None
    regions: Optional[str] = None
    website_url: Optional[str] = None
    logo_url: Optional[str] = None

class PartnerHubResponse(BaseModel):
    id: str
    user_id: str
    is_visible: bool
    business_name: Optional[str] = None
    business_description: Optional[str] = None
    travel_types: Optional[str] = None
    countries: Optional[str] = None
    regions: Optional[str] = None
    website_url: Optional[str] = None
    logo_url: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  ACCOUNT — TRUST & VERIFICATION
# ════════════════════════════════════════
class TrustVerificationUpdate(BaseModel):
    identity_verified: Optional[bool] = None
    email_verified: Optional[bool] = None
    phone_verified: Optional[bool] = None
    business_verified: Optional[bool] = None
    id_document_url: Optional[str] = None
    business_doc_url: Optional[str] = None

class TrustVerificationResponse(BaseModel):
    id: str
    user_id: str
    identity_verified: bool
    email_verified: bool
    phone_verified: bool
    business_verified: bool
    id_document_url: Optional[str] = None
    business_doc_url: Optional[str] = None
    trust_level: int
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  ACCOUNT — NOTIFICATION SETTINGS
# ════════════════════════════════════════
class NotificationSettingsUpdate(BaseModel):
    booking_confirmed: Optional[bool] = None
    booking_cancelled: Optional[bool] = None
    payment_received: Optional[bool] = None
    new_review: Optional[bool] = None
    new_enquiry: Optional[bool] = None
    team_updates: Optional[bool] = None
    marketing_emails: Optional[bool] = None
    weekly_summary: Optional[bool] = None

class NotificationSettingsResponse(BaseModel):
    id: str
    user_id: str
    booking_confirmed: bool
    booking_cancelled: bool
    payment_received: bool
    new_review: bool
    new_enquiry: bool
    team_updates: bool
    marketing_emails: bool
    weekly_summary: bool
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  ACCOUNT — WIDGET CONFIG
# ════════════════════════════════════════
class WidgetConfigUpdate(BaseModel):
    trips_widget_enabled: Optional[bool] = None
    reviews_widget_enabled: Optional[bool] = None
    contact_widget_enabled: Optional[bool] = None
    widget_theme: Optional[str] = None
    primary_color: Optional[str] = None

class WidgetConfigResponse(BaseModel):
    id: str
    user_id: str
    trips_widget_enabled: bool
    reviews_widget_enabled: bool
    contact_widget_enabled: bool
    widget_theme: str
    primary_color: Optional[str] = None
    api_key: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  ACCOUNT — CRM EMAIL SETTINGS
# ════════════════════════════════════════
class CRMEmailSettingsUpdate(BaseModel):
    # Only the user's preference can be changed here; the mailbox, tokens and
    # connection state come from the OAuth callback only (platform tests 25/11 §3.3).
    sync_enabled: Optional[bool] = None

class CRMEmailSettingsResponse(BaseModel):
    id: str
    user_id: str
    provider: Optional[str] = None
    email_address: Optional[str] = None
    is_connected: bool
    sync_enabled: bool
    last_synced_at: Optional[datetime] = None
    last_error: Optional[str] = None
    gmail_configured: bool = False
    outlook_configured: bool = False
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# Site-wide marketing stats (manually entered from the CRM, not derived from
# trip/booking data) shown on the public trips site.
class SiteStatsUpdate(BaseModel):
    countries_visited: Optional[str] = None
    clients_per_year: Optional[str] = None

class SiteStatsResponse(BaseModel):
    countries_visited: Optional[str] = None
    clients_per_year: Optional[str] = None

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  SITE REVIEWS (public trips-site Reviews section)
# ════════════════════════════════════════
class SiteReviewCreate(BaseModel):
    # Client feedback 02/11 #14: name, country/city, trip, date, text, optional
    # photo and rating, order and an on/off switch. Date/trip may be unknown for
    # imported reviews.
    trip_title: str = ""
    month: str = ""
    year: int = 0
    content: str
    author_name: Optional[str] = None
    location: Optional[str] = None
    trip_slug: Optional[str] = None
    photo_url: Optional[str] = None
    rating: Optional[int] = None
    sort_order: Optional[int] = None
    is_active: bool = True


class SiteReviewUpdate(BaseModel):
    trip_title: Optional[str] = None
    month: Optional[str] = None
    year: Optional[int] = None
    content: Optional[str] = None
    author_name: Optional[str] = None
    location: Optional[str] = None
    trip_slug: Optional[str] = None
    photo_url: Optional[str] = None
    rating: Optional[int] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None


class SiteReviewResponse(BaseModel):
    id: str
    trip_title: Optional[str] = None
    month: Optional[str] = None
    year: Optional[int] = None
    content: str
    created_at: datetime
    author_name: Optional[str] = None
    rating: Optional[float] = None
    location: Optional[str] = None
    trip_slug: Optional[str] = None
    photo_url: Optional[str] = None
    sort_order: Optional[int] = 0
    is_active: Optional[bool] = True
    # "manual" (Admin → Content → Reviews) or "google" (Google Places, when configured).
    source: Optional[str] = "manual"

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  CMS PAGES (generic page/section content for the trips website)
# ════════════════════════════════════════
class CmsSectionUpsert(BaseModel):
    title: Optional[str] = None
    subtitle: Optional[str] = None
    body: Optional[str] = None
    image_url: Optional[str] = None
    media_json: Optional[str] = None
    sort_order: Optional[int] = None


class CmsSectionItemUpsert(BaseModel):
    title: Optional[str] = None
    subtitle: Optional[str] = None
    body: Optional[str] = None
    image_url: Optional[str] = None
    link_url: Optional[str] = None
    sort_order: Optional[int] = None


class CmsSectionItemResponse(BaseModel):
    id: str
    title: Optional[str] = None
    subtitle: Optional[str] = None
    body: Optional[str] = None
    image_url: Optional[str] = None
    link_url: Optional[str] = None
    sort_order: int

    class Config:
        from_attributes = True


class CmsSectionResponse(BaseModel):
    id: str
    section_key: str
    title: Optional[str] = None
    subtitle: Optional[str] = None
    body: Optional[str] = None
    image_url: Optional[str] = None
    media_json: Optional[str] = None
    sort_order: Optional[int] = 0
    updated_at: Optional[datetime] = None
    items: List[CmsSectionItemResponse] = []

    class Config:
        from_attributes = True


class CmsPageResponse(BaseModel):
    id: str
    slug: str
    title: Optional[str] = None
    is_published: bool
    sections: List[CmsSectionResponse] = []

    class Config:
        from_attributes = True


class CmsPageCreate(BaseModel):
    slug: str
    title: Optional[str] = None
    is_published: Optional[bool] = True


class CmsPageUpdate(BaseModel):
    slug: Optional[str] = None
    title: Optional[str] = None
    is_published: Optional[bool] = None


class CmsFormFieldUpsert(BaseModel):
    name: Optional[str] = None
    label: Optional[str] = None
    field_type: Optional[str] = None
    required: Optional[bool] = None
    options: Optional[List[str]] = None
    sort_order: Optional[int] = None


class CmsFormFieldResponse(BaseModel):
    id: str
    name: str
    label: str
    field_type: str
    required: bool
    options: Optional[List[str]] = None
    sort_order: int

    class Config:
        from_attributes = True


class CmsFormResponse(BaseModel):
    id: str
    form_key: str
    title: Optional[str] = None
    description: Optional[str] = None
    button_text: Optional[str] = None
    success_message: Optional[str] = None
    fields: List[CmsFormFieldResponse] = []

    class Config:
        from_attributes = True


class CmsFormUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    button_text: Optional[str] = None
    success_message: Optional[str] = None


# ════════════════════════════════════════
#  ACCOUNT — CHANGE PASSWORD
# ════════════════════════════════════════
class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


# ════════════════════════════════════════
#  ACCOUNT — PORTAL DISCOUNTS
# ════════════════════════════════════════
class PortalDiscountCreate(BaseModel):
    code: str
    type: str
    value: float
    max_uses: Optional[int] = None
    expires_at: Optional[datetime] = None
    category: Optional[str] = "discount"  # "discount" | "promotion_password"
    description: Optional[str] = None


# ════════════════════════════════════════
#  NETWORK — PARTNER DIRECTORY
# ════════════════════════════════════════
class PartnerDirectoryResponse(BaseModel):
    id: str
    user_id: str
    business_name: Optional[str] = None
    business_description: Optional[str] = None
    travel_types: Optional[str] = None
    countries: Optional[str] = None
    regions: Optional[str] = None
    website_url: Optional[str] = None
    logo_url: Optional[str] = None
    trust_level: int = 0
    review_count: int = 0
    avg_rating: float = 0.0

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  NETWORK — MARKETPLACE POSTS
# ════════════════════════════════════════
class MarketplacePostCreate(BaseModel):
    type: str
    title: str
    description: str
    tags: Optional[str] = None

class MarketplacePostUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[str] = None

class MarketplacePostResponse(BaseModel):
    id: str
    user_id: str
    type: str
    title: str
    description: str
    tags: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  NETWORK — CONNECTION REQUESTS
# ════════════════════════════════════════
class ConnectionRequestCreate(BaseModel):
    to_user_id: str
    post_id: Optional[str] = None
    message: Optional[str] = None

class ConnectionRequestResponse(BaseModel):
    id: str
    from_user_id: str
    to_user_id: str
    post_id: Optional[str] = None
    message: Optional[str] = None
    status: str
    created_at: datetime
    updated_at: Optional[datetime] = None
    from_partner_name: Optional[str] = None
    to_partner_name: Optional[str] = None

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  PUBLIC TOURS (architectural-canvas contract)
# ════════════════════════════════════════
class PublicTourMetaOut(BaseModel):
    label: str
    value: str

class PublicListMeta(BaseModel):
    total: int
    page: Optional[int] = None
    limit: Optional[int] = None

class PublicTourDeparture(BaseModel):
    tourId: Optional[str] = None  # departures from trip_metadata (schedule editor) have no Tour row id
    date: str  # ISO date, e.g. "2026-11-05"
    returnDate: Optional[str] = None
    availableSlots: int
    # QA 12/12 #4: last day online booking is open (departure − lead days,
    # app/booking_window.py). Closed from the day after, in Europe/Madrid.
    bookingClosesOn: Optional[str] = None

class PublicPackageOut(BaseModel):
    """Structured package option for the public booking wizard's "Select Package"
    step — built from Trip.trip_metadata (see crud._wizard_packages_detailed), the
    same data the operator's Create Trip wizard already captures."""
    id: str
    name: str
    price: float
    currency: str = "EUR"
    type: Optional[str] = None
    min_pax: Optional[int] = None
    max_pax: Optional[int] = None
    description: Optional[str] = None
    depositAmount: Optional[float] = None
    installmentCount: Optional[int] = None
    # Set when the package is sold at its reduced price (trip_metadata.priceDisplay
    # "reduced" / "all"): ``price`` is the reduced price, this the full price.
    originalPrice: Optional[float] = None


class PublicAddonOut(BaseModel):
    """Structured add-on option for the public booking wizard's "Select Add-ons"
    step — built from Trip.trip_metadata (see crud._wizard_addons_detailed)."""
    id: str
    name: str
    price: float
    currency: str = "EUR"
    description: Optional[str] = None
    depositAmount: Optional[float] = None
    installmentCount: Optional[int] = None
    limit: Optional[int] = None


class PublicImageFrame(BaseModel):
    """Photo framing chosen in the admin (client feedback 05/12 #24): focal
    point in % of the photo, zoom 1..3, fill ("cover") or fit ("contain")."""
    x: float = 50
    y: float = 50
    zoom: float = 1
    fit: str = "cover"


class PublicTourListItem(BaseModel):
    slug: str
    title: str
    city: str
    country: Optional[str] = None
    continent: Optional[str] = None
    # QA 12/12 #5: language-independent region for the map filters —
    # "europe" | "americas" | "asia-me" | "other" (crud.region_code). Never
    # translated, unlike ``continent``.
    regionCode: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    # Slug of the linked we_travel destination when it is a Tours city
    # (destination_type 'tours' / 'both'), else null — see crud._tours_destination_slug.
    destinationSlug: Optional[str] = None
    heroImage: str
    # Framing of the hero photo (its galleryItems[].frame); null = default
    # (centred, fill) — see crud.hero_image_frame.
    heroImageFrame: Optional[PublicImageFrame] = None
    gallery: List[str] = []
    meta: List[PublicTourMetaOut] = []
    relatedSlugs: List[str] = []
    # Real bookable departures (we_travel_service.Tour rows) — powers the trip card's
    # calendar button on /trips as well as the detail page's date picker.
    departures: List[PublicTourDeparture] = []
    # Rough next-occurrence estimate (YYYY-MM-DD) derived from trip_metadata.months[]
    # when no real Tour row exists yet — a low-confidence marketing-only fallback so
    # trips without a formal booking date can still be sorted chronologically
    # (e.g. "More departures"). Never a real bookable date -- see crud._estimated_next_date.
    estimatedNextDate: Optional[str] = None
    status: Optional[str] = None
    # See crud.trip_to_public_list_item -- "Book Now" vs "Book This Tour", sourced
    # from the WordPress import's checkout-widget presence, not hardcoded.
    bookingCtaLabel: Optional[str] = None
    price: Optional[str] = None
    # Published price (client feedback 05/12 #2/#4) — see crud.trip_price_fields:
    # originalPrice = the real price struck through when ``price`` is the reduced
    # one; clubPrice = the Architecture Trips Club price; priceDisplay = the
    # admin's choice "real" | "reduced" | "club" | "all". Prices are formatted
    # like ``price`` ("€ 2,650"); catalogue trips have none.
    originalPrice: Optional[str] = None
    clubPrice: Optional[str] = None
    priceDisplay: Optional[str] = "real"
    # Derived from the trip's soonest real Tour departure (falls back to the
    # wizard's manual start_date/end_date range when no departure is scheduled
    # yet) — see crud._trip_calendar_info. Never hardcoded/static.
    dates: Optional[str] = None
    month: Optional[str] = None
    duration_days: Optional[int] = None
    duration: Optional[str] = None
    min_pax: Optional[int] = None
    max_pax: Optional[int] = None
    customizable: Optional[bool] = None
    is_bookable: Optional[bool] = True
    vat_rate: Optional[float] = 0.0
    # Client trip type (Nov 2026): "open" | "past" | "catalogue" — see crud.trip_type_of.
    tripType: Optional[str] = None
    # Itinerary places (day titles, overnight cities, hotels) for the site searcher.
    searchText: Optional[str] = None
    # Last change of the trip (ISO 8601) — the websites' sitemap <lastmod>.
    updatedAt: Optional[str] = None
    # Booking lead time (also on the list since QA 12/12 #4: departure lists
    # mark closed departures).
    bookingLeadDays: Optional[int] = None

class PublicTourProgramDay(BaseModel):
    date: str
    title: str
    body: str
    images: List[str] = []

class PublicHotelItem(BaseModel):
    image: Optional[str] = None
    title: str
    location: Optional[str] = None
    price: Optional[str] = None
    rating: Optional[str] = None

class PublicTransportOption(BaseModel):
    mode: str
    departureCity: str
    price: Optional[str] = None

class PublicTourDetail(PublicTourListItem):
    description: List[str] = []
    sourceUrl: Optional[str] = None
    # Extra fields consumed by artchitectours-grid-journey's trip detail page —
    # additive only, architectural-canvas ignores fields it doesn't read.
    price: Optional[str] = None
    duration: Optional[str] = None
    dates: Optional[str] = None
    status: Optional[str] = None
    program: List[PublicTourProgramDay] = []
    highlights: List[str] = []
    hotels: List[PublicHotelItem] = []
    transport: List[PublicTransportOption] = []
    bookingConditions: List[str] = []
    cancellation: List[str] = []
    included: List[str] = []
    notIncluded: List[str] = []
    addons: List[str] = []
    # Structured versions of packages/addons for the public booking wizard — the
    # customer-facing "Select Package" / "Select Add-ons" steps read these instead
    # of parsing prices back out of the display strings above.
    packages: List[PublicPackageOut] = []
    addonsDetailed: List[PublicAddonOut] = []
    # checkoutQuestions / postBookingTasks (admin-only trip_metadata) are not
    # served publicly: no website renders or collects them (audit 30/11 B6).
    tasks: List[dict] = []
    customParagraphs: List[dict] = []
    hasProgramPdf: bool = False
    # Languages (en/es/fr) with an uploaded programme PDF; others are generated.
    programPdfLanguages: List[str] = []
    # "About this trip" as sanitized HTML from the admin rich-text editor.
    descriptionHtml: Optional[str] = None
    # Gallery photos with caption / alt text / linked itinerary day (0-based) and,
    # when not the default, ``frame`` {x, y, zoom, fit} (client feedback 05/12 #24).
    galleryItems: List[dict] = []
    # Per-trip switch: show the "arrange your own hotel" note (never on Open trips).
    allowOwnAccommodation: bool = False
    # Booking defaults (platform tests 25/11 #2.15): the trip's own values from
    # the wizard, else Site settings → Booking defaults.
    bookingLeadDays: Optional[int] = None
    cancellationTerms: List[dict] = []   # [{"period": "More than 90 days", "charge": "15%"}]
    cancellationNote: Optional[str] = None
    # QA 12/12 #4: the balance of a deposit booking is due this many days
    # before departure (Site settings → Booking defaults).
    balanceDueDays: Optional[int] = None
    # Deposit per traveller charged when a package has no depositAmount.
    defaultDepositPerTraveler: Optional[float] = None
    # True when served through a signed admin preview link (draft / unpublished).
    isPreview: bool = False

class PublicTourListResponse(BaseModel):
    data: List[PublicTourListItem]
    meta: PublicListMeta


# ════════════════════════════════════════
#  PUBLIC DESTINATIONS (architectural-canvas contract)
# ════════════════════════════════════════
class PublicDestinationOut(BaseModel):
    slug: str
    name: str
    country: str
    continent: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    image: str
    description: str
    sourceUrl: Optional[str] = None
    is_featured: Optional[bool] = False
    destination_type: Optional[str] = None

class BankTransferSettings(BaseModel):
    bankAccountHolder: Optional[str] = None
    bankIban: Optional[str] = None
    bankSwift: Optional[str] = None
    bankName: Optional[str] = None


# ── Payment methods administration (client feedback 26/11) ──
# Built by payment_settings.py. Never carries gateway secrets.
class PaymentGatewayStatus(BaseModel):
    configured: bool = False          # env credentials present
    mode: Optional[str] = None        # "sandbox" | "live" where the gateway has one


class PaymentMethodsGateways(BaseModel):
    paypal: PaymentGatewayStatus
    stripe: PaymentGatewayStatus
    openbanking: PaymentGatewayStatus


class PaymentMethodsSettingsResponse(BaseModel):
    paypal_enabled: bool = True
    stripe_enabled: bool = True
    openbanking_enabled: bool = True
    bank_transfer_enabled: bool = True
    bank_account_holder: Optional[str] = None
    bank_iban: Optional[str] = None
    bank_swift: Optional[str] = None
    bank_name: Optional[str] = None
    bank_transfer_instructions: Optional[str] = None
    bank_details_configured: bool = False   # holder + IBAN entered
    gateways: PaymentMethodsGateways
    updated_at: Optional[datetime] = None


class PaymentMethodsSettingsUpdate(BaseModel):
    """Partial update: only the fields sent are changed. Send "" to clear a
    bank detail."""
    paypal_enabled: Optional[bool] = None
    stripe_enabled: Optional[bool] = None
    openbanking_enabled: Optional[bool] = None
    bank_transfer_enabled: Optional[bool] = None
    bank_account_holder: Optional[str] = None
    bank_iban: Optional[str] = None
    bank_swift: Optional[str] = None
    bank_name: Optional[str] = None
    bank_transfer_instructions: Optional[str] = None


class PublicPaymentMethodsResponse(BaseModel):
    # A gateway is true only when its admin switch is on AND it is configured.
    paypal_enabled: bool = False
    stripe_enabled: bool = False
    openbanking_enabled: bool = False
    # Admin switch only: a bank-transfer booking is allowed even when the
    # details below are not entered yet (then show "Our team will send you
    # the bank transfer details by email.").
    bank_transfer_enabled: bool = True
    bank_details_configured: bool = False
    bank_account_holder: Optional[str] = None
    bank_iban: Optional[str] = None
    bank_swift: Optional[str] = None
    bank_name: Optional[str] = None
    bank_transfer_instructions: Optional[str] = None

class PublicDestinationListResponse(BaseModel):
    data: List[PublicDestinationOut]
    meta: PublicListMeta

class PublicRegionCount(BaseModel):
    region: str
    count: int

class PublicRegionsResponse(BaseModel):
    data: List[PublicRegionCount]


# ════════════════════════════════════════
#  MARKETING & MESSAGING
# ════════════════════════════════════════

class CampaignCreate(BaseModel):
    title: str
    subject: str
    content: str
    target_list: str = "newsletter"
    scheduled_at: Optional[datetime] = None

class CampaignUpdate(BaseModel):
    title: Optional[str] = None
    subject: Optional[str] = None
    content: Optional[str] = None
    target_list: Optional[str] = None
    scheduled_at: Optional[datetime] = None
    status: Optional[str] = None

class CampaignResponse(BaseModel):
    id: str
    title: str
    subject: str
    content: str
    status: str
    target_list: str
    scheduled_at: Optional[datetime] = None
    sent_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True

class SMSSendRequest(BaseModel):
    phone: str
    message: str
    contact_id: Optional[str] = None

class SMSLogResponse(BaseModel):
    id: str
    contact_id: Optional[str] = None
    phone: str
    message: str
    status: str
    sent_at: datetime

    class Config:
        from_attributes = True

class WhatsAppSendRequest(BaseModel):
    phone: str
    message: str
    contact_id: Optional[str] = None

class WhatsAppLogResponse(BaseModel):
    id: str
    contact_id: Optional[str] = None
    phone: str
    message: str
    status: str
    sent_at: datetime

    class Config:
        from_attributes = True


class MarketingListUpdateRequest(BaseModel):
    name: str
    folder: Optional[str] = "Your First Folder"

class MarketingListResponse(BaseModel):
    id: str
    name: str
    folder: str
    contacts_count: int
    created_at: datetime

    class Config:
        from_attributes = True



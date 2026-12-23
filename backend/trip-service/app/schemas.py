from datetime import date, datetime
from typing import Any, Dict, List, Optional
from uuid import UUID
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

# CRM inquiry lifecycle (plan Step 5 / Phase 2). The legacy values
# ('received'/'in_review'/'responded'/'closed') are kept valid so existing
# rows and any client still sending them don't break — new inquiries default
# to "New" going forward (see models.TripInquiry.status default), and admin
# UIs should offer the new set.
LEGACY_INQUIRY_STATUSES = ("received", "in_review", "responded", "closed")
INQUIRY_LIFECYCLE_STATUSES = ("New", "In Progress", "Qualified", "Converted", "Closed", "Lost")
VALID_INQUIRY_STATUSES = LEGACY_INQUIRY_STATUSES + INQUIRY_LIFECYCLE_STATUSES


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
    wetravel_uuid: Optional[str] = None
    we_travel_trip_id: Optional[str] = None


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


class TripUpdateSchema(BaseModel):
    """Partial update: only fields explicitly provided are changed.
    A provided list (including an empty one) fully replaces the existing list."""
    destination: Optional[str] = None
    country: Optional[str] = None
    region: Optional[str] = None
    image: Optional[str] = None
    month: Optional[str] = None
    dates: Optional[str] = None
    price: Optional[str] = None
    status: Optional[str] = None
    duration: Optional[str] = None
    map: Optional[TripMapSchema] = None
    wetravel_uuid: Optional[str] = None

    intro: Optional[str] = None
    participants: Optional[str] = None
    highlightsTag: Optional[str] = None

    program: Optional[List[TripProgramDaySchema]] = None
    highlights: Optional[List[str]] = None
    hotels: Optional[List[str]] = None
    bookingConditions: Optional[List[str]] = None
    cancellation: Optional[List[str]] = None
    included: Optional[List[str]] = None
    notIncluded: Optional[List[str]] = None
    addons: Optional[List[str]] = None

    @model_validator(mode="after")
    def validate_status(self) -> "TripUpdateSchema":
        if self.status is not None and self.status not in ("Open", "Sold out", "Completed"):
            raise ValueError("status must be one of 'Open', 'Sold out', 'Completed'")
        return self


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


class BookingListItemSchema(BaseModel):
    id: UUID
    tripSlug: str
    name: str
    email: EmailStr
    phone: str
    travelers: int
    paymentMethod: str
    createdAt: datetime

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# Inquiry (contact form)
# ---------------------------------------------------------------------------

class InquiryCreateSchema(BaseModel):
    firstName: str
    lastName: str
    email: EmailStr
    phone: Optional[str] = None
    destination: Optional[str] = None
    groupSize: Optional[int] = None
    inquiryType: Optional[str] = "Newsletter Subscription"
    message: Optional[str] = "Newsletter subscription request."
    language: Optional[str] = "English"
    # SEO-20 / GDPR: marketing consent is never implied. A client that omits the
    # field must NOT be subscribed; only an explicit true opts the visitor in.
    subscribeNewsletter: bool = False
    interests: Optional[str] = None
    country: Optional[str] = None
    favorite_destinations: Optional[str] = None
    # Client feedback 23/11 §4 (Tours contact forms): own columns instead of
    # being embedded in the message.
    city: Optional[str] = Field(default=None, max_length=150)
    preferredDate: Optional[date] = None
    packageType: Optional[str] = Field(default=None, max_length=100)
    duration: Optional[str] = Field(default=None, max_length=50)
    # Which website/form sent it, e.g. "Tours Website · contact". Only values
    # starting with a known website name are stored (see crud.create_inquiry).
    source: Optional[str] = Field(default=None, max_length=80)
    # Google reCAPTCHA v2 token — sent by forms that show the widget (Catalog "Get My Budget").
    recaptchaToken: Optional[str] = None
    # Bot trap (spam_guard.py): hidden honeypot input (must stay empty) and how
    # long the form was open. Both optional; absent = not judged.
    website: Optional[str] = Field(default=None, max_length=200)
    formElapsedMs: Optional[int] = Field(default=None, ge=0)
    # cf261126 contact-data: admin-added CMS form fields as {key: value}; saved
    # on the inquiry (extra_fields) and on the contact via the field dictionary.
    # Form fields 01/12: answers whose key is an inquiry column (postalCode,
    # nationality, company, ...) are ALSO saved in that column.
    fields: Optional[Dict[str, Any]] = None
    # ── Form fields 01/12: one trip.inquiries column each ──
    addressStreet: Optional[str] = Field(default=None, max_length=200)
    addressNumber: Optional[str] = Field(default=None, max_length=30)
    addressFloor: Optional[str] = Field(default=None, max_length=60)
    postalCode: Optional[str] = Field(default=None, max_length=20)
    province: Optional[str] = Field(default=None, max_length=120)
    dateOfBirth: Optional[str] = Field(default=None, max_length=30)
    nationality: Optional[str] = Field(default=None, max_length=120)
    passportNumber: Optional[str] = Field(default=None, max_length=40)
    vatNumber: Optional[str] = Field(default=None, max_length=60)
    company: Optional[str] = Field(default=None, max_length=200)
    profession: Optional[str] = Field(default=None, max_length=120)
    # GDPR: the form's required privacy-policy checkbox (None = older client).
    privacyConsent: Optional[bool] = None
    # The Club application form calls its free-text field "notes".
    notes: Optional[str] = Field(default=None, max_length=4000)


class InquiryResponseSchema(BaseModel):
    id: str
    status: str


class LeadDownloadSchema(BaseModel):
    """Email-gated PDF download on the trips website: the trips catalogue
    (home page) or a programmed trip's programme (trip page). The PDF URL is
    resolved server-side from the CMS / trip record — never taken from the
    client — so this endpoint can't be used to mail arbitrary links."""
    email: EmailStr
    firstName: Optional[str] = None
    lastName: Optional[str] = None
    kind: str  # "catalogue" | "programme"
    tripSlug: Optional[str] = None
    language: Optional[str] = "English"
    # Site language code (en / es / fr): picks the PDF and email language.
    lang: Optional[str] = None
    subscribeNewsletter: bool = False
    # GDPR consent from the form's required privacy-policy checkbox. None =
    # an older client without the checkbox (accepted, stored as not captured).
    privacyConsent: Optional[bool] = None
    pageUrl: Optional[str] = None
    recaptchaToken: Optional[str] = None


class LeadDownloadResponseSchema(BaseModel):
    id: str
    status: str
    downloadUrl: str
    isPdf: bool
    emailSent: bool


class InquiryStatusUpdateSchema(BaseModel):
    status: str

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: str) -> str:
        if v not in VALID_INQUIRY_STATUSES:
            raise ValueError(f"status must be one of {VALID_INQUIRY_STATUSES}")
        return v


class InquiryUpdateSchema(BaseModel):
    firstName: Optional[str] = None
    lastName: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    destination: Optional[str] = None
    # Form fields 01/12: the admin can correct every stored form field.
    city: Optional[str] = Field(default=None, max_length=150)
    country: Optional[str] = Field(default=None, max_length=120)
    addressStreet: Optional[str] = Field(default=None, max_length=200)
    addressNumber: Optional[str] = Field(default=None, max_length=30)
    addressFloor: Optional[str] = Field(default=None, max_length=60)
    postalCode: Optional[str] = Field(default=None, max_length=20)
    province: Optional[str] = Field(default=None, max_length=120)
    dateOfBirth: Optional[str] = Field(default=None, max_length=30)
    nationality: Optional[str] = Field(default=None, max_length=120)
    passportNumber: Optional[str] = Field(default=None, max_length=40)
    vatNumber: Optional[str] = Field(default=None, max_length=60)
    company: Optional[str] = Field(default=None, max_length=200)
    profession: Optional[str] = Field(default=None, max_length=120)
    preferredDate: Optional[date] = None
    packageType: Optional[str] = Field(default=None, max_length=100)
    duration: Optional[str] = Field(default=None, max_length=50)
    interests: Optional[str] = Field(default=None, max_length=500)
    favorite_destinations: Optional[str] = Field(default=None, max_length=500)
    groupSize: Optional[int] = None
    inquiryType: Optional[str] = None
    message: Optional[str] = None
    language: Optional[str] = None
    subscribeNewsletter: Optional[bool] = None
    status: Optional[str] = None
    assigned_user_id: Optional[str] = None

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in VALID_INQUIRY_STATUSES:
            raise ValueError(f"status must be one of {VALID_INQUIRY_STATUSES}")
        return v


class InquiryListItemSchema(BaseModel):
    id: UUID
    firstName: str
    lastName: str
    email: EmailStr
    phone: Optional[str] = None
    destination: Optional[str] = None
    groupSize: Optional[int] = None
    inquiryType: Optional[str] = None
    message: Optional[str] = None
    language: Optional[str] = None
    subscribeNewsletter: bool
    status: str
    createdAt: datetime
    interests: Optional[str] = None
    country: Optional[str] = None
    favorite_destinations: Optional[str] = None
    # Produced by crud.serialize_inquiry but previously undeclared, so FastAPI
    # dropped them from the list/update responses (cf261126 B3).
    city: Optional[str] = None
    preferredDate: Optional[str] = None
    packageType: Optional[str] = None
    duration: Optional[str] = None
    source: Optional[str] = None
    brevoContactId: Optional[str] = None
    # Answers to admin-added form fields (extra_fields["fields"]).
    formFields: Optional[dict] = None
    # Form fields 01/12
    addressStreet: Optional[str] = None
    addressNumber: Optional[str] = None
    addressFloor: Optional[str] = None
    postalCode: Optional[str] = None
    province: Optional[str] = None
    dateOfBirth: Optional[str] = None
    nationality: Optional[str] = None
    passportNumber: Optional[str] = None
    vatNumber: Optional[str] = None
    company: Optional[str] = None
    profession: Optional[str] = None
    privacyConsent: Optional[bool] = None
    privacyConsentAt: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Newsletter
# ---------------------------------------------------------------------------

class NewsletterCreateSchema(BaseModel):
    email: EmailStr
    # Form fields 01/12: optional subscriber details (own columns).
    firstName: Optional[str] = Field(default=None, max_length=120)
    lastName: Optional[str] = Field(default=None, max_length=120)
    language: Optional[str] = Field(default=None, max_length=60)
    source: Optional[str] = Field(default=None, max_length=80)


class NewsletterResponseSchema(BaseModel):
    status: str


class NewsletterListItemSchema(BaseModel):
    id: UUID
    email: EmailStr
    createdAt: datetime
    firstName: Optional[str] = None
    lastName: Optional[str] = None
    language: Optional[str] = None
    source: Optional[str] = None
    consentAt: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Site Stats
# ---------------------------------------------------------------------------

class SiteStatsResponseSchema(BaseModel):
    countries_visited: Optional[str] = None
    clients_per_year: Optional[str] = None

    class Config:
        from_attributes = True


class SiteStatsUpdateSchema(BaseModel):
    countries_visited: Optional[str] = None
    clients_per_year: Optional[str] = None

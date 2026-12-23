from sqlalchemy import Column, String, Integer, Float, Boolean, ForeignKey, DateTime, Date, Text, Enum, UniqueConstraint, JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import uuid
import enum

from .db_config import Base


def generate_uuid():
    return str(uuid.uuid4())


# ════════════════════════════════════════
#  ENUMS
# ════════════════════════════════════════
class ContactStatus(str, enum.Enum):
    LEAD = "Lead"
    CUSTOMER = "Customer"

class TripStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    UPCOMING = "UPCOMING"
    ACTIVE = "ACTIVE"
    PAST = "PAST"
    ARCHIVED = "ARCHIVED"
    CANCELLED = "CANCELLED"
    DEACTIVATED = "DEACTIVATED"
    PUBLISHED = "PUBLISHED"
    DRAFT_LOWER = "draft"
    UPCOMING_LOWER = "upcoming"
    ACTIVE_LOWER = "active"
    PAST_LOWER = "past"
    ARCHIVED_LOWER = "archived"
    CANCELLED_LOWER = "cancelled"
    DEACTIVATED_LOWER = "deactivated"
    PUBLISHED_LOWER = "published"

    @classmethod
    def _missing_(cls, value):
        if isinstance(value, str):
            val_upper = value.upper()
            for member in cls:
                if member.value == val_upper:
                    return member
        return cls.DRAFT

class PackageType(str, enum.Enum):
    SHARED = "Shared"
    PRIVATE = "Private"

    @classmethod
    def _missing_(cls, value):
        if isinstance(value, str):
            val_upper = value.upper()
            if val_upper == "SHARED":
                return cls.SHARED
            if val_upper == "PRIVATE":
                return cls.PRIVATE
        return cls.SHARED

class UserRole(str, enum.Enum):
    ADMIN = "admin"
    MANAGER = "manager"
    STAFF = "staff"
    CUSTOMER = "customer"
    GUIDE = "guide"
    SUPPLIER = "supplier"

class BookingStatus(str, enum.Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    COMPLETED = "completed"

class ItineraryDocStatus(str, enum.Enum):
    DRAFT = "Draft"
    SHARED = "Shared"
    CONFIRMED = "Confirmed"
    DRAFT_UPPER = "DRAFT"
    SHARED_UPPER = "SHARED"
    CONFIRMED_UPPER = "CONFIRMED"


# ════════════════════════════════════════
#  IDENTITY
# ════════════════════════════════════════
class User(Base):
    __tablename__ = "users"
    id              = Column(String, primary_key=True, default=generate_uuid)
    # Unique as stored AND ignoring case/blanks since 02/12
    # (uq_we_travel_users_email_ci, unique_constraints_021226.py).
    email           = Column(String, unique=True, index=True)
    hashed_password = Column(String)
    full_name       = Column(String, nullable=True)
    first_name      = Column(String, nullable=True)
    last_name       = Column(String, nullable=True)
    phone           = Column(String, nullable=True)
    country         = Column(String, nullable=True)
    job_title       = Column(String, nullable=True)
    role            = Column(Enum(UserRole), default=UserRole.CUSTOMER)
    is_active       = Column(Boolean, default=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())
    # Per-user admin UI preferences (client feedback 26/11): an object keyed by
    # area, e.g. {"dashboard": {...}, "contactsColumns": [...]}. JSONB on
    # Postgres (plain JSON elsewhere, for the SQLite test harness).
    preferences     = Column(JSON().with_variant(JSONB(), "postgresql"), nullable=True, default=dict)
    # cf261126 users (U5): invited by a Master User, password not set yet.
    invite_pending  = Column(Boolean, nullable=True, default=False)


class Session(Base):
    __tablename__ = "sessions"
    id            = Column(String, primary_key=True, default=generate_uuid)
    user_id       = Column(String, ForeignKey("users.id"))
    refresh_token = Column(String, unique=True)
    expires_at    = Column(DateTime(timezone=True))


# ════════════════════════════════════════
#  CRM
# ════════════════════════════════════════
class Contact(Base):
    __tablename__ = "contacts"
    id             = Column(String, primary_key=True, default=generate_uuid)
    crm_contact_id = Column(String, unique=True, nullable=True)
    first_name     = Column(String, index=True)
    last_name      = Column(String, index=True)
    # One CRM contact per email, ignoring case/blanks (02/12 partial unique
    # index uq_we_travel_contacts_email_ci; contacts without email allowed).
    email          = Column(String, index=True)
    phone          = Column(String, nullable=True)
    landline_phone = Column(String, nullable=True)
    status         = Column(Enum(ContactStatus), default=ContactStatus.LEAD)
    source         = Column(String, nullable=True)
    company        = Column(String, nullable=True)
    job_title      = Column(String, nullable=True)
    address        = Column(Text, nullable=True)
    description    = Column(Text, nullable=True)
    # ── Contact profile 23/12: the traveller details the old WeTravel guest
    # profile held (structured address, identity, interests, emergency contact).
    # Past trips and relatives live in their own tables below.
    address_street     = Column(String(200), nullable=True)
    address_number     = Column(String(30), nullable=True)
    address_floor      = Column(String(60), nullable=True)
    postal_code        = Column(String(20), nullable=True)
    city               = Column(String(120), nullable=True)
    province           = Column(String(120), nullable=True)
    country            = Column(String(120), nullable=True)
    nationality        = Column(String(120), nullable=True)
    date_of_birth      = Column(Date, nullable=True)
    passport_number    = Column(String(40), nullable=True)
    vat_number         = Column(String(60), nullable=True)
    preferred_language = Column(String(60), nullable=True)
    dietary_requirements = Column(Text, nullable=True)
    interests          = Column(JSON, nullable=True)  # list of strings
    emergency_contact_name         = Column(String(200), nullable=True)
    emergency_contact_phone        = Column(String(60), nullable=True)
    emergency_contact_relationship = Column(String(60), nullable=True)
    created_at     = Column(DateTime(timezone=True), server_default=func.now())
    updated_at     = Column(DateTime(timezone=True), onupdate=func.now())

    opportunities = relationship("Opportunity", back_populates="contact")
    notes         = relationship("Note", back_populates="contact")
    crm_tasks     = relationship("CRMTask", back_populates="contact")
    activity_logs = relationship("ActivityLog", back_populates="contact")


class ContactRelative(Base):
    """Relatives / travel companions of a contact (contact profile 23/12)."""
    __tablename__ = "contact_relatives"
    id            = Column(String, primary_key=True, default=generate_uuid)
    contact_id    = Column(String, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    first_name    = Column(String(120), nullable=True)
    last_name     = Column(String(120), nullable=True)
    relationship_type = Column("relationship", String(60), nullable=True)  # spouse, child, parent, friend…
    email         = Column(String(255), nullable=True)
    phone         = Column(String(60), nullable=True)
    date_of_birth = Column(Date, nullable=True)
    is_emergency_contact = Column(Boolean, default=False, nullable=False)
    notes         = Column(Text, nullable=True)
    created_at    = Column(DateTime(timezone=True), server_default=func.now())


class ContactPastTrip(Base):
    """A trip the contact did before (or outside) this platform — the
    "past trips registration" of the old WeTravel profile. Trips booked here
    are read from the bookings and not duplicated in this table."""
    __tablename__ = "contact_past_trips"
    id         = Column(String, primary_key=True, default=generate_uuid)
    contact_id = Column(String, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    trip_name  = Column(String(255), nullable=False)
    destination = Column(String(200), nullable=True)
    trip_date  = Column(Date, nullable=True)
    year       = Column(Integer, nullable=True)
    notes      = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class PipelineStage(Base):
    __tablename__ = "pipeline_stages"
    id          = Column(String, primary_key=True, default=generate_uuid)
    name        = Column(String, unique=True)
    description = Column(Text, nullable=True)
    color_code  = Column(String, nullable=True)
    order_index = Column(Integer, default=0)

    opportunities = relationship("Opportunity", back_populates="stage")


class Opportunity(Base):
    __tablename__ = "opportunities"
    id               = Column(String, primary_key=True, default=generate_uuid)
    title            = Column(String)
    contact_id       = Column(String, ForeignKey("contacts.id"))
    stage_id         = Column(String, ForeignKey("pipeline_stages.id"))
    source           = Column(String, nullable=True)
    value            = Column(Float, nullable=True)
    # Owner (platform tests 25/11 §3.1): staff user id, no FK so the column can be
    # added to existing databases with ALTER TABLE; validated by the API.
    assigned_to      = Column(String, nullable=True, index=True)
    last_activity_at = Column(DateTime(timezone=True), server_default=func.now())
    created_at       = Column(DateTime(timezone=True), server_default=func.now())
    updated_at       = Column(DateTime(timezone=True), onupdate=func.now())

    contact            = relationship("Contact", back_populates="opportunities")
    stage              = relationship("PipelineStage", back_populates="opportunities")
    opportunity_trips  = relationship("OpportunityTrip", back_populates="opportunity", cascade="all, delete-orphan")


class OpportunityTrip(Base):
    __tablename__ = "opportunity_trips"
    id             = Column(String, primary_key=True, default=generate_uuid)
    opportunity_id = Column(String, ForeignKey("opportunities.id", ondelete="CASCADE"))
    trip_id        = Column(String, ForeignKey("trips.id", ondelete="CASCADE"))
    created_at     = Column(DateTime(timezone=True), server_default=func.now())

    opportunity = relationship("Opportunity", back_populates="opportunity_trips")
    trip        = relationship("Trip")


class Note(Base):
    __tablename__ = "notes"
    id         = Column(String, primary_key=True, default=generate_uuid)
    contact_id = Column(String, ForeignKey("contacts.id"))
    # Optional: the opportunity the note was written on (no FK, see Opportunity.assigned_to).
    opportunity_id = Column(String, nullable=True, index=True)
    body       = Column(Text)
    created_by = Column(String, ForeignKey("users.id"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    contact = relationship("Contact", back_populates="notes")


class CRMTask(Base):
    __tablename__ = "crm_tasks"
    id          = Column(String, primary_key=True, default=generate_uuid)
    contact_id  = Column(String, ForeignKey("contacts.id"))
    title       = Column(String)
    due_date    = Column(DateTime(timezone=True), nullable=True)
    completed   = Column(Boolean, default=False)
    assigned_to = Column(String, ForeignKey("users.id"), nullable=True)
    # Platform tests 25/11 §3.2 (no FKs on the added columns, see Opportunity.assigned_to).
    opportunity_id   = Column(String, nullable=True, index=True)
    created_by       = Column(String, nullable=True)
    created_at       = Column(DateTime(timezone=True), server_default=func.now())
    completed_at     = Column(DateTime(timezone=True), nullable=True)
    reminder_sent_on = Column(String(10), nullable=True)  # "YYYY-MM-DD" of the last reminder email

    contact = relationship("Contact", back_populates="crm_tasks")


class ActivityLog(Base):
    __tablename__ = "activity_logs"
    id          = Column(String, primary_key=True, default=generate_uuid)
    contact_id  = Column(String, ForeignKey("contacts.id"))
    type        = Column(String)
    description = Column(Text)
    opportunity_id = Column(String, nullable=True, index=True)
    user_id        = Column(String, nullable=True)
    created_at  = Column(DateTime(timezone=True), server_default=func.now())

    contact = relationship("Contact", back_populates="activity_logs")


# ════════════════════════════════════════
#  CATALOGUE
# ════════════════════════════════════════
class Destination(Base):
    __tablename__ = "destinations"
    id          = Column(String, primary_key=True, default=generate_uuid)
    slug        = Column(String(150), unique=True, nullable=True)
    name        = Column(String)
    country     = Column(String)
    region      = Column(String, nullable=True)
    description = Column(Text, nullable=True)
    cover_image = Column(String, nullable=True)
    is_featured = Column(Boolean, default=False)
    destination_type = Column(String, default="tours")
    latitude    = Column(Float, nullable=True)
    longitude   = Column(Float, nullable=True)

    trips = relationship("Trip", back_populates="destination_rel")


class Trip(Base):
    __tablename__ = "trips"
    id             = Column(String, primary_key=True, default=generate_uuid)
    # Trip ID: unique as typed (ix_we_travel_trips_trip_ref) and ignoring
    # case/blanks (uq_we_travel_trips_trip_ref_ci, 02/12) — TripCRUD.trip_ref_owner.
    trip_ref       = Column(String, nullable=True, unique=True, index=True)
    title          = Column(String)
    destination    = Column(String)
    destination_id = Column(String, ForeignKey("destinations.id"), nullable=True)
    description    = Column(Text, nullable=True)
    duration_days  = Column(Integer, nullable=True)
    min_pax        = Column(Integer, nullable=True)
    max_pax        = Column(Integer, nullable=True)
    cover_image    = Column(String, nullable=True)
    includes       = Column(Text, nullable=True)
    excludes       = Column(Text, nullable=True)
    category       = Column(String, nullable=True)
    slug           = Column(String, nullable=True, unique=True)
    start_date     = Column(DateTime(timezone=True), nullable=True)
    end_date       = Column(DateTime(timezone=True), nullable=True)
    status         = Column(Enum(TripStatus, values_callable=lambda obj: [e.value for e in obj]), default=TripStatus.DRAFT)
    trip_metadata  = Column(Text, nullable=True)
    customizable   = Column(Boolean, default=False, nullable=True)
    duration       = Column(String, nullable=True)
    waitlist_enabled = Column(Boolean, default=False, nullable=True)
    # True once the ES/FR versions (trip_translations) have been generated and
    # stored. Set by the publish flow; a trip is never published without it.
    translations_ready = Column(Boolean, default=False, nullable=True)
    created_at     = Column(DateTime(timezone=True), server_default=func.now())
    updated_at     = Column(DateTime(timezone=True), onupdate=func.now())

    destination_rel = relationship("Destination", back_populates="trips")
    packages        = relationship("TripPackage", back_populates="trip", cascade="all, delete")
    # Ordered like the admin shows them: stage, then the drag & drop order (platform tests 25/11 #2.1).
    tasks           = relationship("ParticipantTask", back_populates="trip", cascade="all, delete",
                                   order_by="[ParticipantTask.stage, ParticipantTask.sort_order, ParticipantTask.title]")
    tours           = relationship("Tour", back_populates="trip")
    itineraries     = relationship("Itinerary", back_populates="trip", cascade="all, delete")
    resources       = relationship("Resource", back_populates="trip")


class TripPublishNotification(Base):
    """Ledger of which subscribers were already emailed about which trip, so a trip
    that gets unpublished/republished (or a background task retried) never sends
    the same subscriber a duplicate 'new trip' email."""
    __tablename__ = "trip_publish_notifications"
    __table_args__ = (UniqueConstraint("trip_id", "subscriber_email", name="uq_trip_notification_trip_email"),)

    id               = Column(String, primary_key=True, default=generate_uuid)
    trip_id          = Column(String, ForeignKey("trips.id"), nullable=False)
    subscriber_email = Column(String, nullable=False)
    sent_at          = Column(DateTime(timezone=True), server_default=func.now())


class Resource(Base):
    __tablename__ = "resources"
    id            = Column(String, primary_key=True, default=generate_uuid)
    trip_id       = Column(String, ForeignKey("trips.id"), nullable=True)
    resource_type = Column(String, default="accommodation")
    name          = Column(String)
    quantity      = Column(Integer, default=1)
    capacity      = Column(Integer, nullable=True)
    shareable     = Column(Boolean, default=False)
    created_at    = Column(DateTime(timezone=True), server_default=func.now())

    trip = relationship("Trip", back_populates="resources")


class TripPackage(Base):
    __tablename__ = "trip_packages"
    id                 = Column(String, primary_key=True, default=generate_uuid)
    trip_id            = Column(String, ForeignKey("trips.id"))
    name               = Column(String)
    price              = Column(Float)
    type               = Column(Enum(PackageType), default=PackageType.SHARED)
    min_pax            = Column(Integer, nullable=True)
    max_pax            = Column(Integer, nullable=True)
    description        = Column(Text, nullable=True)
    currency           = Column(String, default="USD")
    deposit_amount     = Column(Float, nullable=True)
    installment_count  = Column(Integer, nullable=True)

    trip = relationship("Trip", back_populates="packages")


class ParticipantTask(Base):
    __tablename__ = "participant_tasks"
    id           = Column(String, primary_key=True, default=generate_uuid)
    trip_id      = Column(String, ForeignKey("trips.id"))
    title        = Column(String)
    description  = Column(Text, nullable=True)
    is_mandatory = Column(Boolean, default=False)
    stage        = Column(String(50), default="registration")
    # What the participant fills in (client feedback 02/11 #4):
    # text | textarea | file | checkbox | select | date. `options` = JSON list (select).
    task_type    = Column(String(30), default="text")
    options      = Column(Text, nullable=True)
    # Position inside its stage (admin drag & drop, platform tests 25/11 #2.1).
    sort_order   = Column(Integer, default=0, nullable=True)

    trip = relationship("Trip", back_populates="tasks")


class Tour(Base):
    __tablename__ = "tours"
    id              = Column(String, primary_key=True, default=generate_uuid)
    trip_id         = Column(String, ForeignKey("trips.id"))
    departure_date  = Column(DateTime(timezone=True))
    return_date     = Column(DateTime(timezone=True))
    status          = Column(String, default="scheduled")
    available_slots = Column(Integer)
    booked_slots    = Column(Integer, default=0)
    guide_id        = Column(String, ForeignKey("guides.id"), nullable=True)

    trip     = relationship("Trip", back_populates="tours")
    guide    = relationship("Guide", back_populates="tours")
    bookings = relationship("Booking", back_populates="tour")


class CRMCalendarEvent(Base):
    """Standalone calendar entries for the CRM's own Calendar tab. Kept fully
    separate from `Tour` (the Manage Dates / website booking departures) so
    adding or removing an entry here never touches Manage Dates data, and
    vice versa."""
    __tablename__ = "crm_calendar_events"
    id              = Column(String, primary_key=True, default=generate_uuid)
    trip_id         = Column(String, ForeignKey("trips.id"), nullable=True)
    departure_date  = Column(DateTime(timezone=True))
    return_date     = Column(DateTime(timezone=True))
    status          = Column(String, default="scheduled")
    available_slots = Column(Integer, nullable=True)
    booked_slots    = Column(Integer, default=0)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    trip = relationship("Trip")


class Itinerary(Base):
    __tablename__ = "itineraries"
    id             = Column(String, primary_key=True, default=generate_uuid)
    trip_id        = Column(String, ForeignKey("trips.id"))
    day_number     = Column(Integer)
    title          = Column(String)
    description    = Column(Text, nullable=True)
    overnight_city = Column(String, nullable=True)
    # JSON array of real photo URLs for this specific day (sourced from the trip's
    # WordPress content, e.g. a per-day [gallery] shortcode or day-N image) — powers
    # the itinerary hover-to-preview image on the trip detail page.
    images         = Column(Text, nullable=True)

    trip = relationship("Trip", back_populates="itineraries")


# ════════════════════════════════════════
#  COMMERCE
# ════════════════════════════════════════
class Booking(Base):
    __tablename__ = "bookings"
    id           = Column(String, primary_key=True, default=generate_uuid)
    tour_id      = Column(String, ForeignKey("tours.id"))
    customer_id  = Column(String, ForeignKey("users.id"))
    status       = Column(Enum(BookingStatus), default=BookingStatus.PENDING)
    total_price  = Column(Float)
    deposit_paid = Column(Float, default=0)
    balance_due  = Column(Float)
    notes        = Column(Text, nullable=True)
    discount_id  = Column(String, ForeignKey("discounts.id"), nullable=True)
    package_id   = Column(String, ForeignKey("trip_packages.id"), nullable=True)
    # Language of the public site the booking was made from ("en", "es", "fr", ...),
    # sent by that site's frontend. NULL for bookings made before this was recorded.
    source_language = Column(String(16), nullable=True)
    # Client feedback 26/11 (unified payments report): when the remaining
    # balance is due (departure − site_settings booking.balanceDueDays, never
    # before the booking date; the deposit is due at booking) and how many
    # travellers were booked (requested quantity).
    balance_due_date = Column(Date, nullable=True)
    pax_count    = Column(Integer, nullable=True)
    # ── Form fields 01/12 ("every form field has its own DB column") ──────
    # What the customer chose on the booking form. departure_date is the date
    # they picked even when no departure row matched it (tour_id then points
    # at the fallback departure, see public_bookings._get_or_create_tour).
    departure_date      = Column(Date, nullable=True)
    tour_schedule       = Column(String(20), nullable=True)   # tours: morning / afternoon
    start_time          = Column(String(20), nullable=True)   # tours: "10:00"
    tour_duration       = Column(String(10), nullable=True)   # tours: 4h / 8h
    payment_amount_type = Column(String(20), nullable=True)   # full / deposit
    payment_method      = Column(String(30), nullable=True)   # paypal / card / openbank / bank
    # Contact person who made the booking, as typed on the form (users keeps
    # the customer's first values; these are the values of THIS booking).
    contact_first_name  = Column(String(120), nullable=True)
    contact_last_name   = Column(String(120), nullable=True)
    contact_email       = Column(String(255), nullable=True)
    contact_phone       = Column(String(60), nullable=True)
    contact_country     = Column(String(120), nullable=True)
    customer_comments   = Column(Text, nullable=True)
    # Invoice / billing details (person or company). Filled from the lead
    # traveller's address when the form has no separate billing section.
    billing_name        = Column(String(200), nullable=True)
    billing_vat_number  = Column(String(60), nullable=True)
    billing_street      = Column(String(200), nullable=True)
    billing_number      = Column(String(30), nullable=True)
    billing_floor       = Column(String(60), nullable=True)
    billing_postal_code = Column(String(20), nullable=True)
    billing_city        = Column(String(120), nullable=True)
    billing_province    = Column(String(120), nullable=True)
    billing_country     = Column(String(120), nullable=True)
    # Consents given on the form (NULL = not captured / older client).
    terms_accepted_at   = Column(DateTime(timezone=True), nullable=True)
    privacy_consent_at  = Column(DateTime(timezone=True), nullable=True)
    newsletter_opt_in   = Column(Boolean, nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())

    tour         = relationship("Tour", back_populates="bookings")
    customer     = relationship("User")
    package      = relationship("TripPackage")
    participants = relationship("BookingParticipant", back_populates="booking", cascade="all, delete")
    addon_lines  = relationship("BookingAddon", back_populates="booking", cascade="all, delete-orphan")
    payments     = relationship("Payment", back_populates="booking")
    invoice      = relationship("Invoice", back_populates="booking", uselist=False)
    discount     = relationship("Discount", back_populates="bookings")


class BookingParticipant(Base):
    __tablename__ = "booking_participants"
    id              = Column(String, primary_key=True, default=generate_uuid)
    # NOT NULL since 02/12 (unique_constraints_021226.PLANNED_NOT_NULL; the
    # migration only applies it when no traveller row lacks a booking).
    booking_id      = Column(String, ForeignKey("bookings.id"), nullable=False)
    first_name      = Column(String)
    last_name       = Column(String)
    passport_number = Column(String, nullable=True)
    dob             = Column(DateTime(timezone=True), nullable=True)
    nationality     = Column(String, nullable=True)
    email           = Column(String, nullable=True)
    phone           = Column(String, nullable=True)
    # JSON-encoded string: {"addons": [...], "insurance": {...}, "esim": {...}, "dietary": "..."}
    extra_data      = Column(Text, nullable=True)
    # ── Form fields 01/12: the booking form's traveller fields, one column each ──
    vat_number         = Column(String(60), nullable=True)
    address_street     = Column(String(200), nullable=True)
    address_number     = Column(String(30), nullable=True)
    address_floor      = Column(String(60), nullable=True)
    postal_code        = Column(String(20), nullable=True)
    city               = Column(String(120), nullable=True)
    province           = Column(String(120), nullable=True)
    country            = Column(String(120), nullable=True)
    preferred_language = Column(String(60), nullable=True)
    notes              = Column(Text, nullable=True)
    is_lead            = Column(Boolean, nullable=True)

    booking = relationship("Booking", back_populates="participants")


class BookingAddon(Base):
    """One add-on line of a public booking (name, quantity, unit price) —
    form fields 01/12. Before this only the add-on names were kept, copied into
    every participant's extra_data."""
    __tablename__ = "booking_addons"
    id          = Column(String, primary_key=True, default=generate_uuid)
    booking_id  = Column(String, ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False, index=True)
    name        = Column(String(200), nullable=False)
    quantity    = Column(Integer, default=1)
    unit_price  = Column(Float, nullable=True)
    line_total  = Column(Float, nullable=True)
    created_at  = Column(DateTime(timezone=True), server_default=func.now())

    booking = relationship("Booking", back_populates="addon_lines")


class Payment(Base):
    __tablename__ = "payments"
    id                         = Column(String, primary_key=True, default=generate_uuid)
    booking_id                 = Column(String, ForeignKey("bookings.id"))
    amount                     = Column(Float)
    currency                   = Column(String, default="USD")
    method                     = Column(String)
    status                     = Column(String)
    provider_ref               = Column(String, nullable=True)
    stripe_payment_intent_id   = Column(String, nullable=True, index=True)
    stripe_checkout_session_id = Column(String, nullable=True)
    receipt_url                = Column(String, nullable=True)
    refund_status              = Column(String, default="none")
    refunded_amount            = Column(Float, default=0.0)
    # Unique when set (uq_we_travel_payments_idempotency_key, 02/12).
    idempotency_key            = Column(String, nullable=True, index=True)
    customer_name              = Column(String, nullable=True)
    customer_email             = Column(String, nullable=True)
    raw_metadata               = Column(Text, nullable=True)
    # When the money was actually received (set when the status first becomes
    # a paid status — see crud.PAID_STATUSES). NULL for pending/failed rows.
    paid_at                    = Column(DateTime(timezone=True), nullable=True)
    # Soft reference to we_travel.payment_links.id for payments made through a
    # personalised payment link (no FK: payment_links.payment_id already points
    # back here and a two-way FK would be circular).
    payment_link_id            = Column(String, nullable=True, index=True)
    created_at                 = Column(DateTime(timezone=True), server_default=func.now())

    booking = relationship("Booking", back_populates="payments")
    refunds = relationship("Refund", back_populates="payment")


class Refund(Base):
    __tablename__ = "refunds"
    id         = Column(String, primary_key=True, default=generate_uuid)
    payment_id = Column(String, ForeignKey("payments.id"))
    amount     = Column(Float)
    reason     = Column(Text, nullable=True)
    status     = Column(String, default="pending")

    payment = relationship("Payment", back_populates="refunds")


class PaymentLink(Base):
    __tablename__ = "payment_links"
    id                         = Column(String, primary_key=True, default=generate_uuid)
    token                      = Column(String, unique=True, index=True, nullable=False)
    client_name                = Column(String, nullable=False)
    client_email               = Column(String, nullable=False)
    client_phone               = Column(String, nullable=True)
    tour_reference             = Column(String, nullable=True)
    description                = Column(Text, nullable=True)
    amount                     = Column(Float, nullable=False)
    currency                   = Column(String, default="EUR", nullable=False)
    status                     = Column(String, default="pending", index=True, nullable=False)  # pending, paid, expired, failed, cancelled
    expires_at                 = Column(DateTime(timezone=True), nullable=False)
    paid_at                    = Column(DateTime(timezone=True), nullable=True)
    payment_method             = Column(String, nullable=True)
    provider_ref               = Column(String, nullable=True)
    stripe_payment_intent_id   = Column(String, nullable=True, index=True)
    stripe_checkout_session_id = Column(String, nullable=True)
    paypal_order_id            = Column(String, nullable=True, index=True)
    payment_id                 = Column(String, ForeignKey("payments.id"), nullable=True)
    # Optional booking this link collects money for (soft reference). When
    # unset, mark_paid() tries to resolve one from tour_reference.
    booking_id                 = Column(String, nullable=True, index=True)
    created_by                 = Column(String, nullable=True)
    created_at                 = Column(DateTime(timezone=True), server_default=func.now())
    updated_at                 = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    payment = relationship("Payment", foreign_keys=[payment_id])


class BookingNotification(Base):
    """Ledger of transactional / reminder emails sent for bookings (both regular trips
    and Make Your Own Trip). Guarantees strict deduplication across retries, background
    sweeps, and rescheduled trips."""
    __tablename__ = "booking_notifications"
    __table_args__ = (
        UniqueConstraint(
            "booking_id", "notification_type", "reference_id", "recipient_email",
            name="uq_booking_notification_ledger",
        ),
    )

    id                = Column(String, primary_key=True, default=generate_uuid)
    booking_id        = Column(String, index=True, nullable=False)
    booking_type      = Column(String(20), default="regular")  # "regular" or "mot"
    notification_type = Column(String(50), index=True, nullable=False)  # "booking_confirmation", "payment_receipt", "payment_reminder", "departure_reminder_7d"
    recipient_email   = Column(String(255), index=True, nullable=False)
    reference_id      = Column(String(255), index=True, nullable=True)  # payment_id, schedule_row_id, or departure_date string "YYYY-MM-DD"
    language          = Column(String(10), default="en")
    status            = Column(String(20), default="sent")  # "sent" or "failed"
    error_message     = Column(Text, nullable=True)
    sent_at           = Column(DateTime(timezone=True), server_default=func.now())


class SupplierPayment(Base):
    __tablename__ = "supplier_payments"
    id                = Column(String, primary_key=True, default=generate_uuid)
    supplier_id       = Column(String, ForeignKey("suppliers.id"))
    booking_id        = Column(String, ForeignKey("bookings.id"), nullable=True)
    supplier_name     = Column(String, nullable=True)
    amount_payable    = Column(Float, default=0.0)
    currency          = Column(String, default="USD")
    payment_status    = Column(String, default="pending")
    settlement_status = Column(String, default="unsettled")
    created_at        = Column(DateTime(timezone=True), server_default=func.now())
    settled_at        = Column(DateTime(timezone=True), nullable=True)

    supplier = relationship("Supplier")
    booking  = relationship("Booking")


class PayoutAccount(Base):
    __tablename__ = "payout_accounts"
    id                = Column(String, primary_key=True, default=generate_uuid)
    user_id           = Column(String, ForeignKey("users.id"), nullable=True)
    stripe_account_id = Column(String, nullable=True, unique=True)
    account_name      = Column(String, nullable=True)
    account_type      = Column(String, default="express")
    country           = Column(String, default="US")
    currency          = Column(String, default="USD")
    is_active         = Column(Boolean, default=True)
    details_submitted = Column(Boolean, default=False)
    payouts_enabled   = Column(Boolean, default=False)
    created_at        = Column(DateTime(timezone=True), server_default=func.now())


class Payout(Base):
    __tablename__ = "payouts"
    id                = Column(String, primary_key=True, default=generate_uuid)
    payout_account_id = Column(String, ForeignKey("payout_accounts.id"), nullable=True)
    amount            = Column(Float)
    currency          = Column(String, default="USD")
    stripe_payout_id  = Column(String, nullable=True)
    transfer_status   = Column(String, default="pending")
    arrival_date      = Column(DateTime(timezone=True), nullable=True)
    created_at        = Column(DateTime(timezone=True), server_default=func.now())

    account = relationship("PayoutAccount")


class VirtualCard(Base):
    __tablename__ = "virtual_cards"
    id               = Column(String, primary_key=True, default=generate_uuid)
    user_id          = Column(String, ForeignKey("users.id"), nullable=True)
    card_holder_name = Column(String)
    last4            = Column(String)
    brand            = Column(String, default="Visa")
    exp_month        = Column(Integer)
    exp_year         = Column(Integer)
    status           = Column(String, default="active")
    spend_limit      = Column(Float, default=1000.0)
    spent_amount     = Column(Float, default=0.0)
    currency         = Column(String, default="USD")
    created_at       = Column(DateTime(timezone=True), server_default=func.now())



class Invoice(Base):
    __tablename__ = "invoices"
    id         = Column(String, primary_key=True, default=generate_uuid)
    booking_id = Column(String, ForeignKey("bookings.id"))
    number     = Column(String, unique=True)
    pdf_url    = Column(String, nullable=True)
    issued_at  = Column(DateTime(timezone=True), server_default=func.now())

    booking = relationship("Booking", back_populates="invoice")


class Discount(Base):
    __tablename__ = "discounts"
    id         = Column(String, primary_key=True, default=generate_uuid)
    # Unique as typed and ignoring case/blanks (uq_we_travel_discounts_code_ci, 02/12).
    code       = Column(String, unique=True)
    type       = Column(String)  # "percent" | "amount"
    value      = Column(Float)
    max_uses   = Column(Integer, nullable=True)
    used_count = Column(Integer, default=0)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    # trip_id NULL = global discount (works on any trip); set = trip-specific,
    # only valid when checking out that one trip. See DiscountCRUD.get_applicable.
    trip_id           = Column(String, ForeignKey("trips.id"), nullable=True)
    # "always" | "dates" | "trip_start" -- how validity is evaluated. "dates" uses
    # valid_from/expires_at as a literal window; "trip_start" uses
    # valid_before_days_from_trip_start relative to the tour's departure date.
    validity_type      = Column(String, default="always")
    valid_from         = Column(DateTime(timezone=True), nullable=True)
    valid_before_days_from_trip_start = Column(Integer, nullable=True)
    category           = Column(String, default="discount", nullable=True)  # "discount" | "promotion_password"
    description        = Column(String, nullable=True)  # e.g. "COAM College of Architects Member Pass"
    created_at         = Column(DateTime(timezone=True), server_default=func.now())

    bookings = relationship("Booking", back_populates="discount")
    trip     = relationship("Trip")


# ════════════════════════════════════════
#  OPERATIONS
# ════════════════════════════════════════
class Guide(Base):
    __tablename__ = "guides"
    id              = Column(String, primary_key=True, default=generate_uuid)
    user_id         = Column(String, ForeignKey("users.id"))
    bio             = Column(Text, nullable=True)
    languages       = Column(String, nullable=True)
    specializations = Column(String, nullable=True)
    rating          = Column(Float, default=0)

    tours       = relationship("Tour", back_populates="guide")
    assignments = relationship("GuideAssignment", back_populates="guide")


class GuideAssignment(Base):
    __tablename__ = "guide_assignments"
    id           = Column(String, primary_key=True, default=generate_uuid)
    guide_id     = Column(String, ForeignKey("guides.id"))
    tour_id      = Column(String, ForeignKey("tours.id"))
    status       = Column(String, default="pending")
    confirmed_at = Column(DateTime(timezone=True), nullable=True)

    guide = relationship("Guide", back_populates="assignments")


class Supplier(Base):
    __tablename__ = "suppliers"
    id            = Column(String, primary_key=True, default=generate_uuid)
    name          = Column(String)
    type          = Column(String)
    contact_email = Column(String, nullable=True)
    contact_phone = Column(String, nullable=True)
    country       = Column(String, nullable=True)

    services = relationship("SupplierService", back_populates="supplier", cascade="all, delete")


class SupplierService(Base):
    __tablename__ = "supplier_services"
    id          = Column(String, primary_key=True, default=generate_uuid)
    supplier_id = Column(String, ForeignKey("suppliers.id"))
    name        = Column(String)
    description = Column(Text, nullable=True)
    unit_price  = Column(Float)
    currency    = Column(String, default="USD")

    supplier = relationship("Supplier", back_populates="services")


# ════════════════════════════════════════
#  CONTENT
# ════════════════════════════════════════
class BlogPost(Base):
    __tablename__ = "blog_posts"
    id           = Column(String, primary_key=True, default=generate_uuid)
    wp_post_id   = Column(Integer, unique=True, nullable=True)
    title        = Column(String)
    slug         = Column(String, unique=True)
    body         = Column(Text)
    excerpt      = Column(Text, nullable=True)
    cover_image  = Column(String, nullable=True)
    categories   = Column(String, nullable=True)
    tags         = Column(String, nullable=True)
    # Client feedback 23/11 §5.3: Tours cities this post is about — comma-separated
    # destination slugs (we_travel.destinations.slug). Drives "related posts" on
    # the city page and on every tour page of that city.
    cities       = Column(Text, nullable=True)
    author_name  = Column(String, nullable=True)
    author_id    = Column(String, ForeignKey("users.id"), nullable=True)
    is_published = Column(Boolean, default=False)
    published_at = Column(DateTime(timezone=True), nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())
    updated_at   = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SEOMetadata(Base):
    __tablename__ = "seo_metadata"
    id             = Column(String, primary_key=True, default=generate_uuid)
    page_slug      = Column(String, unique=True)
    og_title       = Column(String, nullable=True)
    og_description = Column(String, nullable=True)
    og_image       = Column(String, nullable=True)


class Redirect(Base):
    __tablename__ = "redirects"
    id          = Column(String, primary_key=True, default=generate_uuid)
    from_path   = Column(String, unique=True)
    to_path     = Column(String)
    status_code = Column(Integer, default=301)


# ════════════════════════════════════════
#  LIBRARY BLOCKS
# ════════════════════════════════════════
class LibraryBlock(Base):
    __tablename__ = "library_blocks"
    id         = Column(String, primary_key=True, default=generate_uuid)
    name       = Column(String)
    block_type = Column(String, default="custom")
    content    = Column(Text, nullable=True)
    owner_id   = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    owner = relationship("User")


# ════════════════════════════════════════
#  MEDIA LIBRARY (every file uploaded through POST /upload)
# ════════════════════════════════════════
class MediaAsset(Base):
    __tablename__ = "media_assets"
    id           = Column(String, primary_key=True, default=generate_uuid)
    url          = Column(String, nullable=False, index=True)
    filename     = Column(String, nullable=True)      # original file name
    content_type = Column(String, nullable=True)
    kind         = Column(String(20), default="file", index=True)  # image | document | video | file
    size         = Column(Integer, nullable=True)     # bytes stored
    width        = Column(Integer, nullable=True)
    height       = Column(Integer, nullable=True)
    uploaded_by  = Column(String, ForeignKey("users.id"), nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    # SEO Phase 2 (app/seo_media.py): per-language texts, {"en": "...", "es": "..."}.
    # Images used on the websites that were not uploaded through /upload get
    # a row (kind "image") when their texts are first saved.
    alt          = Column(JSON, nullable=True)
    caption      = Column(JSON, nullable=True)
    title        = Column(JSON, nullable=True)
    texts_updated_at = Column(DateTime(timezone=True), nullable=True)

    uploader = relationship("User")


# ════════════════════════════════════════
#  ITINERARY DOCUMENTS
# ════════════════════════════════════════
class ItineraryDoc(Base):
    __tablename__ = "itinerary_docs"
    id            = Column(String, primary_key=True, default=generate_uuid)
    name          = Column(String, default="Untitled Itinerary")
    customer_name = Column(String, nullable=True)
    status        = Column(Enum(ItineraryDocStatus), default=ItineraryDocStatus.DRAFT)
    owner_id      = Column(String, ForeignKey("users.id"), nullable=True)
    start_date    = Column(DateTime(timezone=True), nullable=True)
    end_date      = Column(DateTime(timezone=True), nullable=True)
    description   = Column(Text, nullable=True)
    customer_email = Column(String, nullable=True)
    category      = Column(String, default="itinerary")
    trip_id       = Column(String, nullable=True)
    currency      = Column(String, default="EUR")
    feedback_data = Column(Text, nullable=True)
    created_at    = Column(DateTime(timezone=True), server_default=func.now())
    updated_at    = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    owner = relationship("User")


# ════════════════════════════════════════
#  AI
# ════════════════════════════════════════
class AIConversation(Base):
    __tablename__ = "ai_conversations"
    id         = Column(String, primary_key=True, default=generate_uuid)
    user_id    = Column(String, ForeignKey("users.id"))
    context    = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    messages = relationship("AIMessage", back_populates="conversation", cascade="all, delete")


class AIMessage(Base):
    __tablename__ = "ai_messages"
    id              = Column(String, primary_key=True, default=generate_uuid)
    conversation_id = Column(String, ForeignKey("ai_conversations.id"))
    role            = Column(String)
    content         = Column(Text)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    conversation = relationship("AIConversation", back_populates="messages")


class KnowledgeDoc(Base):
    __tablename__ = "knowledge_docs"
    id               = Column(String, primary_key=True, default=generate_uuid)
    title            = Column(String)
    content          = Column(Text)
    source           = Column(String, nullable=True)
    embedding_vector = Column(Text, nullable=True)
    created_at       = Column(DateTime(timezone=True), server_default=func.now())


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"
    id         = Column(String, primary_key=True, default=generate_uuid)
    user_id    = Column(String, ForeignKey("users.id"))
    token      = Column(String, unique=True, index=True)
    expires_at = Column(DateTime(timezone=True))
    used       = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# ════════════════════════════════════════
#  ACCOUNT MODULE
# ════════════════════════════════════════
class TeamMemberRole(str, enum.Enum):
    ADMIN   = "admin"
    MANAGER = "manager"
    STAFF   = "staff"
    VIEWER  = "viewer"


class TeamMember(Base):
    __tablename__ = "team_members"
    id          = Column(String, primary_key=True, default=generate_uuid)
    owner_id    = Column(String, ForeignKey("users.id"))
    user_id     = Column(String, ForeignKey("users.id"), nullable=True)
    email       = Column(String)
    full_name   = Column(String)
    role        = Column(Enum(TeamMemberRole), default=TeamMemberRole.VIEWER)
    permissions = Column(Text, nullable=True)
    is_active   = Column(Boolean, default=True)
    invited_at  = Column(DateTime(timezone=True), server_default=func.now())
    created_at  = Column(DateTime(timezone=True), server_default=func.now())


class TripReview(Base):
    __tablename__ = "trip_reviews"
    id          = Column(String, primary_key=True, default=generate_uuid)
    trip_id     = Column(String, ForeignKey("trips.id"))
    booking_id  = Column(String, ForeignKey("bookings.id"), nullable=True)
    reviewer_id = Column(String, ForeignKey("users.id"))
    rating      = Column(Float)
    title       = Column(String, nullable=True)
    body        = Column(Text)
    is_featured = Column(Boolean, default=False)
    reply       = Column(Text, nullable=True)
    replied_at  = Column(DateTime(timezone=True), nullable=True)
    created_at  = Column(DateTime(timezone=True), server_default=func.now())

    trip     = relationship("Trip")
    reviewer = relationship("User", foreign_keys=[reviewer_id])


class Reference(Base):
    __tablename__ = "user_references"
    id          = Column(String, primary_key=True, default=generate_uuid)
    from_user_id = Column(String, ForeignKey("users.id"))
    to_user_id   = Column(String, ForeignKey("users.id"))
    body        = Column(Text)
    rating      = Column(Float, nullable=True)
    created_at  = Column(DateTime(timezone=True), server_default=func.now())

    from_user = relationship("User", foreign_keys=[from_user_id])
    to_user   = relationship("User", foreign_keys=[to_user_id])


class PaymentMethod(Base):
    __tablename__ = "payment_methods"
    id          = Column(String, primary_key=True, default=generate_uuid)
    user_id     = Column(String, ForeignKey("users.id"))
    type        = Column(String)
    provider    = Column(String)
    provider_id = Column(String)
    last4       = Column(String, nullable=True)
    brand       = Column(String, nullable=True)
    exp_month   = Column(Integer, nullable=True)
    exp_year    = Column(Integer, nullable=True)
    bank_name   = Column(String, nullable=True)
    is_default  = Column(Boolean, default=False)
    created_at  = Column(DateTime(timezone=True), server_default=func.now())


class PartnerHub(Base):
    __tablename__ = "partner_hubs"
    id                   = Column(String, primary_key=True, default=generate_uuid)
    user_id              = Column(String, ForeignKey("users.id"), unique=True)
    is_visible           = Column(Boolean, default=True)
    business_name        = Column(String, nullable=True)
    business_description = Column(Text, nullable=True)
    travel_types         = Column(Text, nullable=True)
    countries            = Column(Text, nullable=True)
    regions              = Column(Text, nullable=True)
    website_url          = Column(String, nullable=True)
    logo_url             = Column(String, nullable=True)
    created_at           = Column(DateTime(timezone=True), server_default=func.now())
    updated_at           = Column(DateTime(timezone=True), onupdate=func.now())


class TrustVerification(Base):
    __tablename__ = "trust_verifications"
    id                 = Column(String, primary_key=True, default=generate_uuid)
    user_id            = Column(String, ForeignKey("users.id"), unique=True)
    identity_verified  = Column(Boolean, default=False)
    email_verified     = Column(Boolean, default=False)
    phone_verified     = Column(Boolean, default=False)
    business_verified  = Column(Boolean, default=False)
    id_document_url    = Column(String, nullable=True)
    business_doc_url   = Column(String, nullable=True)
    trust_level        = Column(Integer, default=0)
    created_at         = Column(DateTime(timezone=True), server_default=func.now())
    updated_at         = Column(DateTime(timezone=True), onupdate=func.now())


class NotificationSettings(Base):
    __tablename__ = "notification_settings"
    id                 = Column(String, primary_key=True, default=generate_uuid)
    user_id            = Column(String, ForeignKey("users.id"), unique=True)
    booking_confirmed  = Column(Boolean, default=True)
    booking_cancelled  = Column(Boolean, default=True)
    payment_received   = Column(Boolean, default=True)
    new_review         = Column(Boolean, default=True)
    new_enquiry        = Column(Boolean, default=True)
    team_updates       = Column(Boolean, default=True)
    marketing_emails   = Column(Boolean, default=False)
    weekly_summary     = Column(Boolean, default=True)
    created_at         = Column(DateTime(timezone=True), server_default=func.now())
    updated_at         = Column(DateTime(timezone=True), onupdate=func.now())


class CompanySettings(Base):
    """Single-row table of company-wide info shown to customers during checkout
    (currently just the bank-transfer receiving account) -- was previously
    hardcoded in the frontend. Not per-user, not per-trip: one physical bank
    account for the whole business."""
    __tablename__ = "company_settings"
    id                  = Column(String, primary_key=True, default=generate_uuid)
    bank_account_holder = Column(String)
    bank_iban           = Column(String)
    bank_swift          = Column(String)
    bank_name           = Column(String)
    # Payment methods administration (client feedback 26/11). A gateway is
    # offered to customers only when its flag is on AND its env credentials
    # are configured (see payment_settings.py). Secrets stay in env vars.
    paypal_enabled             = Column(Boolean, default=True, nullable=True)
    stripe_enabled             = Column(Boolean, default=True, nullable=True)
    openbanking_enabled        = Column(Boolean, default=True, nullable=True)
    bank_transfer_enabled      = Column(Boolean, default=True, nullable=True)
    bank_transfer_instructions = Column(Text, nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())
    updated_at          = Column(DateTime(timezone=True), onupdate=func.now())


class WidgetConfig(Base):
    __tablename__ = "widget_configs"
    id                      = Column(String, primary_key=True, default=generate_uuid)
    user_id                 = Column(String, ForeignKey("users.id"), unique=True)
    trips_widget_enabled    = Column(Boolean, default=False)
    reviews_widget_enabled  = Column(Boolean, default=False)
    contact_widget_enabled  = Column(Boolean, default=False)
    widget_theme            = Column(String, default="light")
    primary_color           = Column(String, nullable=True)
    api_key                 = Column(String, nullable=True, unique=True)
    created_at              = Column(DateTime(timezone=True), server_default=func.now())
    updated_at              = Column(DateTime(timezone=True), onupdate=func.now())


class CRMEmailSettings(Base):
    __tablename__ = "crm_email_settings"
    id             = Column(String, primary_key=True, default=generate_uuid)
    user_id        = Column(String, ForeignKey("users.id"), unique=True)
    provider       = Column(String, nullable=True)
    email_address  = Column(String, nullable=True)
    # Both tokens are stored encrypted (app/integrations/crm_mail.py) and never returned.
    access_token   = Column(Text, nullable=True)
    refresh_token  = Column(Text, nullable=True)
    is_connected   = Column(Boolean, default=False)
    sync_enabled   = Column(Boolean, default=False)
    last_synced_at = Column(DateTime(timezone=True), nullable=True)
    token_expires_at = Column(DateTime(timezone=True), nullable=True)
    last_error     = Column(Text, nullable=True)
    created_at     = Column(DateTime(timezone=True), server_default=func.now())
    updated_at     = Column(DateTime(timezone=True), onupdate=func.now())


class CRMEmailMessage(Base):
    """One email to/from a CRM contact, sent from or synced out of a staff
    user's connected Gmail / Outlook mailbox (platform tests 25/11 §3.3).
    Idempotent by (owner, provider, provider message id)."""
    __tablename__ = "crm_email_messages"
    __table_args__ = (UniqueConstraint("owner_user_id", "provider", "provider_message_id", name="uq_crm_email_provider_msg"),)
    id                  = Column(String, primary_key=True, default=generate_uuid)
    owner_user_id       = Column(String, nullable=False, index=True)
    provider            = Column(String(20), nullable=False)
    provider_message_id = Column(String, nullable=False)
    thread_id           = Column(String, nullable=True, index=True)
    internet_message_id = Column(String, nullable=True)
    contact_id          = Column(String, nullable=True, index=True)
    opportunity_id      = Column(String, nullable=True, index=True)
    direction           = Column(String(3), nullable=False, default="in")  # "in" | "out"
    from_address        = Column(String, nullable=True)
    to_addresses        = Column(Text, nullable=True)   # comma-separated
    cc_addresses        = Column(Text, nullable=True)
    subject             = Column(Text, nullable=True)
    snippet             = Column(Text, nullable=True)
    body_text           = Column(Text, nullable=True)
    body_html           = Column(Text, nullable=True)
    sent_at             = Column(DateTime(timezone=True), nullable=True, index=True)
    is_read             = Column(Boolean, default=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())


# Site-wide marketing stats shown on the public trips site (e.g. "Countries
# visited", "Clients per year"). A single row, manually edited from the CRM —
# deliberately NOT derived from trip/booking counts (business decision: these
# numbers include off-platform history the database doesn't have).
class SiteStats(Base):
    __tablename__ = "site_stats"
    id                 = Column(String, primary_key=True, default=generate_uuid)
    countries_visited  = Column(String, nullable=True)
    clients_per_year   = Column(String, nullable=True)
    created_at         = Column(DateTime(timezone=True), server_default=func.now())
    updated_at         = Column(DateTime(timezone=True), onupdate=func.now())


# Public review quotes shown on the trips website's Reviews section. Manually
# entered from the CRM Content page — deliberately separate from TripReview
# (which is a customer's own rating/reply left against a real booking).
class SiteReview(Base):
    __tablename__ = "site_reviews"
    id          = Column(String, primary_key=True, default=generate_uuid)
    trip_title  = Column(String, nullable=False)
    month       = Column(String, nullable=False)
    year        = Column(Integer, nullable=False)
    content     = Column(Text, nullable=False)
    created_at  = Column(DateTime(timezone=True), server_default=func.now())
    # Client feedback 02/11 #14: reviews carousel fields.
    author_name = Column(String, nullable=True)
    location    = Column(String, nullable=True)   # country / city
    trip_slug   = Column(String, nullable=True)
    photo_url   = Column(String, nullable=True)
    rating      = Column(Integer, nullable=True)  # 1-5, optional
    sort_order  = Column(Integer, default=0)
    is_active   = Column(Boolean, default=True)


# Site-wide settings (client feedback 27/10): company details for the email
# footer, team notification recipients, reminders switch, reviews order.
class SiteSetting(Base):
    __tablename__ = "site_settings"
    key        = Column(String(80), primary_key=True)
    value_json = Column(Text, nullable=False, default="{}")
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# Admin-edited versions of the automatic emails (client feedback 02/11 #13).
# One row per template key + language; no row = the built-in email is sent.
class EmailTemplateOverride(Base):
    __tablename__ = "email_template_overrides"
    __table_args__ = (UniqueConstraint("key", "language", name="uq_email_template_key_lang"),)
    id          = Column(String, primary_key=True, default=generate_uuid)
    key         = Column(String(80), nullable=False, index=True)
    language    = Column(String(5), nullable=False)          # en | es | fr
    subject     = Column(Text, nullable=False)
    body_html   = Column(Text, nullable=False)
    enabled     = Column(Boolean, default=True)
    updated_at  = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# Participant tasks (client feedback 02/11 #4): one private link per booking
# ("My trip tasks" page on the trips site) and the participants' answers.
class ParticipantTaskLink(Base):
    __tablename__ = "participant_task_links"
    id              = Column(String, primary_key=True, default=generate_uuid)
    booking_id      = Column(String, ForeignKey("bookings.id"), unique=True, nullable=False)
    token           = Column(String(64), unique=True, nullable=False, index=True)
    # JSON list of stage keys whose "stage unlocked" email was already sent.
    notified_stages = Column(Text, nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())


class ParticipantTaskResponse(Base):
    __tablename__ = "participant_task_responses"
    __table_args__ = (UniqueConstraint("booking_id", "task_id", "participant_key", name="uq_task_response"),)
    id               = Column(String, primary_key=True, default=generate_uuid)
    booking_id       = Column(String, ForeignKey("bookings.id"), nullable=False, index=True)
    task_id          = Column(String, ForeignKey("participant_tasks.id"), nullable=False)
    # Which traveller answered: booking participant id, or "booking" for one answer per booking.
    participant_key  = Column(String, nullable=False, default="booking")
    participant_name = Column(String, nullable=True)
    response_text    = Column(Text, nullable=True)
    file_url         = Column(String, nullable=True)
    completed        = Column(Boolean, default=False)
    created_at       = Column(DateTime(timezone=True), server_default=func.now())
    updated_at       = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# ════════════════════════════════════════
#  SEO MANAGEMENT (Phase 1 — per-page metadata of the Trips and Tours sites)
# ════════════════════════════════════════
class SeoPage(Base):
    """Search/social metadata of one public URL in one language (app/seo_pages.py).

    One row per (site, path, locale). Empty / NULL fields keep the page's
    built-in value on the website. ``keyword_*`` are editorial only — never
    printed in the page."""
    __tablename__ = "seo_pages"
    __table_args__ = (UniqueConstraint("site", "path", "locale", name="uq_seo_page_site_path_locale"),)
    id                 = Column(String, primary_key=True, default=generate_uuid)
    site               = Column(String(20), nullable=False)    # trips | tours
    path               = Column(String(500), nullable=False)   # normalised site path, e.g. /trips/peru
    locale             = Column(String(5), nullable=False)     # en | es | fr | pt | ca
    page_type          = Column(String(30), nullable=True)     # static | trip | tour | city | country | region | page | post
    entity_id          = Column(String, nullable=True)
    title              = Column(String(300), nullable=True)
    description        = Column(Text, nullable=True)
    canonical_url      = Column(String(1000), nullable=True)
    robots_index       = Column(Boolean, nullable=True)        # NULL = default (index)
    robots_follow      = Column(Boolean, nullable=True)        # NULL = default (follow)
    og_title           = Column(String(300), nullable=True)
    og_description     = Column(Text, nullable=True)
    og_image           = Column(String(1000), nullable=True)
    twitter_card       = Column(String(30), nullable=True)     # summary | summary_large_image
    breadcrumb_label   = Column(String(200), nullable=True)
    keyword_primary    = Column(String(200), nullable=True)
    keywords_secondary = Column(JSON, nullable=True)
    keywords_longtail  = Column(JSON, nullable=True)
    sitemap_include    = Column(Boolean, nullable=True)        # NULL = default (include when indexable)
    schema_types       = Column(JSON, nullable=True)
    status             = Column(String(20), nullable=False, default="published")  # draft | review | published | archived
    source             = Column(String(20), nullable=True)     # admin | legacy (imported from the old CMS SEO entries)
    updated_by         = Column(String, nullable=True)
    created_at         = Column(DateTime(timezone=True), server_default=func.now())
    updated_at         = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SeoLandingPage(Base):
    """City / country landing page of the Trips or Tours site (SEO Phase 2,
    app/seo_landing.py). The city is a row of `destinations` (the master both
    websites use); a country page is identified by the destinations' country
    name. Language versions (slug, H1, intro…) are in SeoLandingLocale; the
    <head> metadata of each version is a seo_pages row for its path."""
    __tablename__ = "seo_landing_pages"
    __table_args__ = (UniqueConstraint("site", "page_type", "destination_id", "country", name="uq_seo_landing_target"),)
    id             = Column(String, primary_key=True, default=generate_uuid)
    site           = Column(String(20), nullable=False)      # trips | tours
    page_type      = Column(String(20), nullable=False)      # city | country
    destination_id = Column(String, ForeignKey("destinations.id"), nullable=True)  # city pages
    country        = Column(String(150), nullable=False)     # country name as in destinations.country
    status         = Column(String(20), nullable=False, default="draft")  # draft | review | published | archived
    hero_image     = Column(String(1000), nullable=True)
    schema_types   = Column(JSON, nullable=True)
    mapping        = Column(JSON, nullable=True)            # Phase 3: {pinned: [slug…], excluded: [slug…]}
    blocks         = Column(JSON, nullable=True)            # Phase 3: ordered blocks (app/seo_blocks.py); NULL = defaults
    # Phase 5 workflow: submitted for review / approved / returned with a comment.
    submitted_by   = Column(String, nullable=True)
    submitted_at   = Column(DateTime(timezone=True), nullable=True)
    approved_by    = Column(String, nullable=True)
    approved_at    = Column(DateTime(timezone=True), nullable=True)
    review_comment = Column(Text, nullable=True)
    published_at   = Column(DateTime(timezone=True), nullable=True)
    updated_by     = Column(String, nullable=True)
    created_at     = Column(DateTime(timezone=True), server_default=func.now())
    updated_at     = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    locales = relationship("SeoLandingLocale", back_populates="landing", cascade="all, delete-orphan")


class SeoLandingLocale(Base):
    """One language version of a landing page: its own slugs, path, H1, intro."""
    __tablename__ = "seo_landing_locales"
    __table_args__ = (
        UniqueConstraint("landing_id", "locale", name="uq_seo_landing_locale"),
        UniqueConstraint("site", "locale", "path", name="uq_seo_landing_path"),
    )
    id               = Column(String, primary_key=True, default=generate_uuid)
    landing_id       = Column(String, ForeignKey("seo_landing_pages.id", ondelete="CASCADE"), nullable=False)
    site             = Column(String(20), nullable=False)
    locale           = Column(String(5), nullable=False)
    country_slug     = Column(String(150), nullable=False)
    city_slug        = Column(String(150), nullable=True)     # NULL for a country page
    path             = Column(String(500), nullable=False)    # /destinations/<country_slug>[/<city_slug>]
    h1               = Column(String(300), nullable=True)
    intro            = Column(Text, nullable=True)
    breadcrumb_label = Column(String(200), nullable=True)
    status           = Column(String(20), nullable=False, default="draft")  # draft | published (this language)
    machine_translated = Column(Boolean, default=False)
    blocks           = Column(JSON, nullable=True)     # Phase 3: {block_id: texts of this language}
    updated_at       = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    landing = relationship("SeoLandingPage", back_populates="locales")


class SeoRole(Base):
    """SEO Management role (Phase 5, app/seo_access.py): the four roles of the
    spec (system, editable permissions except Super Admin) plus roles defined
    by a Super Admin. `permissions` = list of seo_access.PERMISSIONS keys."""
    __tablename__ = "seo_roles"
    key         = Column(String(40), primary_key=True)
    name        = Column(String(80), nullable=False)
    permissions = Column(JSON, nullable=False, default=list)
    system      = Column(Boolean, default=False)
    updated_at  = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SeoUserRole(Base):
    """The SEO role of an Admin Portal user (Master Users are always Super Admin)."""
    __tablename__ = "seo_user_roles"
    user_id    = Column(String, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role_key   = Column(String(40), ForeignKey("seo_roles.key", ondelete="CASCADE"), nullable=False)
    updated_by = Column(String, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SeoLandingVersion(Base):
    """Snapshot of a landing page after a change (Phase 5, app/seo_history.py):
    page fields, language versions with their blocks and the SEO rows of their
    paths. Diff and rollback read these."""
    __tablename__ = "seo_landing_versions"
    __table_args__ = (UniqueConstraint("landing_id", "number", name="uq_seo_landing_version"),)
    id         = Column(String, primary_key=True, default=generate_uuid)
    landing_id = Column(String, ForeignKey("seo_landing_pages.id", ondelete="CASCADE"), nullable=False, index=True)
    number     = Column(Integer, nullable=False)
    action     = Column(String(60), nullable=False)
    snapshot   = Column(JSON, nullable=False)
    user_id    = Column(String, nullable=True)
    user_name  = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class SeoAuditLog(Base):
    """Who changed / published what in SEO Management (Phase 5)."""
    __tablename__ = "seo_audit_logs"
    id          = Column(String, primary_key=True, default=generate_uuid)
    at          = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    user_id     = Column(String, nullable=True)
    user_name   = Column(String(200), nullable=True)
    action      = Column(String(60), nullable=False)
    entity_type = Column(String(40), nullable=False)
    entity_id   = Column(String(200), nullable=True, index=True)
    site        = Column(String(20), nullable=True)
    detail      = Column(JSON, nullable=True)


class SeoPerformanceMetric(Base):
    """Cached Search Console / GA4 / PageSpeed results (Phase 6, app/seo_analytics.py)."""
    __tablename__ = "seo_performance_metrics"
    __table_args__ = (UniqueConstraint("site", "source", "key", name="uq_seo_metric"),)
    id         = Column(String, primary_key=True, default=generate_uuid)
    site       = Column(String(20), nullable=False)
    source     = Column(String(20), nullable=False)   # gsc | ga4 | psi
    key        = Column(String(500), nullable=False)  # report period / page URL
    data       = Column(JSON, nullable=True)
    fetched_at = Column(DateTime(timezone=True), server_default=func.now())


class SeoRedirect(Base):
    """URL redirect of the Trips or Tours site (SEO Phase 2, app/seo_redirects.py).
    `locale` NULL = every language; paths are site paths WITHOUT a language
    prefix. Chains are collapsed and loops refused when saving."""
    __tablename__ = "seo_redirects"
    __table_args__ = (UniqueConstraint("site", "locale", "source", name="uq_seo_redirect_source"),)
    id         = Column(String, primary_key=True, default=generate_uuid)
    site       = Column(String(20), nullable=False)
    locale     = Column(String(5), nullable=True)
    source     = Column(String(500), nullable=False)
    target     = Column(String(1000), nullable=False)
    code       = Column(Integer, nullable=False, default=301)  # 301 | 302
    reason     = Column(String(40), nullable=True)   # manual | slug-change | landing-page | import
    created_by = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# ════════════════════════════════════════
#  CMS PAGES (generic page/section content for the trips website)
# ════════════════════════════════════════
class CmsPage(Base):
    __tablename__ = "cms_pages"
    id           = Column(String, primary_key=True, default=generate_uuid)
    slug         = Column(String, unique=True, nullable=False)
    title        = Column(String, nullable=True)
    is_published = Column(Boolean, default=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())
    updated_at   = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    sections = relationship("CmsSection", back_populates="page", order_by="CmsSection.sort_order", cascade="all, delete-orphan")


class CmsSection(Base):
    __tablename__ = "cms_sections"
    __table_args__ = (UniqueConstraint("page_id", "section_key", name="uq_cms_section_page_key"),)
    id           = Column(String, primary_key=True, default=generate_uuid)
    page_id      = Column(String, ForeignKey("cms_pages.id"), nullable=False)
    section_key  = Column(String, nullable=False)
    title        = Column(Text, nullable=True)
    subtitle     = Column(Text, nullable=True)
    body         = Column(Text, nullable=True)
    image_url    = Column(String, nullable=True)
    # Language-independent structured media config (JSON string). Currently used by
    # the trips home "hero" section to hold {mode: image|video|videos, items: [url,…]}
    # so the admin can switch the hero between one image, one video, or three videos.
    media_json   = Column(Text, nullable=True)
    sort_order   = Column(Integer, default=0)
    updated_at   = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    page  = relationship("CmsPage", back_populates="sections")
    items = relationship("CmsSectionItem", back_populates="section", order_by="CmsSectionItem.sort_order", cascade="all, delete-orphan")
    translations = relationship("CmsSectionTranslation", back_populates="section", cascade="all, delete-orphan")


# Repeatable child rows under a CmsSection — marquee phrases, logo/partner
# tiles, phone-number entries, footer/social links, discount tiers, etc.
# Generic on purpose so one model covers every "collection" content need
# instead of a bespoke table per content type.
class CmsSectionItem(Base):
    __tablename__ = "cms_section_items"
    id         = Column(String, primary_key=True, default=generate_uuid)
    section_id = Column(String, ForeignKey("cms_sections.id"), nullable=False)
    title      = Column(Text, nullable=True)
    subtitle   = Column(Text, nullable=True)
    body       = Column(Text, nullable=True)
    image_url  = Column(String, nullable=True)
    link_url   = Column(String, nullable=True)
    sort_order = Column(Integer, default=0)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    section = relationship("CmsSection", back_populates="items")
    translations = relationship("CmsSectionItemTranslation", back_populates="item", cascade="all, delete-orphan")


# ── Dynamic form builder — lets the admin add/edit/delete/reorder fields on
# the Trips site's contact/newsletter forms without a code change. ──
class CmsForm(Base):
    __tablename__ = "cms_forms"
    id       = Column(String, primary_key=True, default=generate_uuid)
    form_key = Column(String, unique=True, nullable=False)
    title    = Column(String, nullable=True)
    description = Column(Text, nullable=True)
    button_text = Column(String, nullable=True)
    success_message = Column(Text, nullable=True)

    fields = relationship("CmsFormField", back_populates="form", order_by="CmsFormField.sort_order", cascade="all, delete-orphan")


class CmsFormTranslation(Base):
    __tablename__ = "cms_form_translations"
    __table_args__ = (UniqueConstraint("form_key", "language", name="uq_cms_form_trans_key_lang"),)

    id              = Column(String, primary_key=True, default=generate_uuid)
    form_key        = Column(String, nullable=False)
    language        = Column(String(10), nullable=False)
    title           = Column(String, nullable=True)
    description     = Column(Text, nullable=True)
    button_text     = Column(String, nullable=True)
    success_message = Column(Text, nullable=True)


class CmsFormField(Base):
    __tablename__ = "cms_form_fields"
    __table_args__ = (UniqueConstraint("form_id", "name", name="uq_wt_cms_form_field_form_name"),)
    id          = Column(String, primary_key=True, default=generate_uuid)
    form_id     = Column(String, ForeignKey("cms_forms.id"), nullable=False)
    name        = Column(String, nullable=False)
    label       = Column(String, nullable=False)
    field_type  = Column(String, default="text")
    required    = Column(Boolean, default=False)
    options_json = Column(Text, nullable=True)  # JSON-encoded list, for "select"
    sort_order  = Column(Integer, default=0)

    form = relationship("CmsForm", back_populates="fields")

    @property
    def options(self):
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


# ════════════════════════════════════════
#  NETWORK MODULE
# ════════════════════════════════════════
class MarketplacePostType(str, enum.Enum):
    REQUEST    = "request"
    OFFER      = "offer"
    NETWORKING = "networking"


class ConnectionRequestStatus(str, enum.Enum):
    PENDING  = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class MarketplacePost(Base):
    __tablename__ = "marketplace_posts"
    id          = Column(String, primary_key=True, default=generate_uuid)
    user_id     = Column(String, ForeignKey("users.id"))
    type        = Column(Enum(MarketplacePostType))
    title       = Column(String)
    description = Column(Text)
    tags        = Column(Text, nullable=True)
    created_at  = Column(DateTime(timezone=True), server_default=func.now())
    updated_at  = Column(DateTime(timezone=True), onupdate=func.now())

    user        = relationship("User", foreign_keys=[user_id])
    connections = relationship("ConnectionRequest", back_populates="post", cascade="all, delete")


class ConnectionRequest(Base):
    __tablename__ = "connection_requests"
    id           = Column(String, primary_key=True, default=generate_uuid)
    from_user_id = Column(String, ForeignKey("users.id"))
    to_user_id   = Column(String, ForeignKey("users.id"))
    post_id      = Column(String, ForeignKey("marketplace_posts.id"), nullable=True)
    message      = Column(Text, nullable=True)
    status       = Column(Enum(ConnectionRequestStatus), default=ConnectionRequestStatus.PENDING)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())
    updated_at   = Column(DateTime(timezone=True), onupdate=func.now())

    from_user = relationship("User", foreign_keys=[from_user_id])
    to_user   = relationship("User", foreign_keys=[to_user_id])
    post      = relationship("MarketplacePost", back_populates="connections")


# ════════════════════════════════════════
#  MARKETING & MESSAGING
# ════════════════════════════════════════

class Campaign(Base):
    __tablename__ = "marketing_campaigns"
    id           = Column(String, primary_key=True, default=generate_uuid)
    title        = Column(String, nullable=False)
    subject      = Column(String, nullable=False)
    content      = Column(Text, nullable=False)
    status       = Column(String, default="draft")
    target_list  = Column(String, default="newsletter")
    scheduled_at = Column(DateTime(timezone=True), nullable=True)
    sent_at      = Column(DateTime(timezone=True), nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())

class CampaignSend(Base):
    __tablename__ = "marketing_campaign_sends"
    id          = Column(String, primary_key=True, default=generate_uuid)
    campaign_id = Column(String, ForeignKey("marketing_campaigns.id", ondelete="CASCADE"))
    contact_id  = Column(String, ForeignKey("contacts.id", ondelete="CASCADE"))
    status      = Column(String, default="sent")
    sent_at     = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign")
    contact  = relationship("Contact")

class SMSLog(Base):
    __tablename__ = "marketing_sms_logs"
    id         = Column(String, primary_key=True, default=generate_uuid)
    contact_id = Column(String, ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)
    phone      = Column(String, nullable=False)
    message    = Column(Text, nullable=False)
    status     = Column(String, default="sent")
    sent_at    = Column(DateTime(timezone=True), server_default=func.now())

    contact = relationship("Contact")

class WhatsAppLog(Base):
    __tablename__ = "marketing_whatsapp_logs"
    id         = Column(String, primary_key=True, default=generate_uuid)
    contact_id = Column(String, ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)
    phone      = Column(String, nullable=False)
    message    = Column(Text, nullable=False)
    status     = Column(String, default="sent")
    sent_at    = Column(DateTime(timezone=True), server_default=func.now())

    contact = relationship("Contact")


class MarketingList(Base):
    __tablename__ = "marketing_lists"
    id         = Column(String, primary_key=True) # e.g. "3", "4", "5"
    name       = Column(String, nullable=False)
    folder     = Column(String, default="Your First Folder")
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class TranslationCache(Base):
    __tablename__ = "translation_cache"
    id              = Column(Integer, primary_key=True, index=True)
    text_hash       = Column(String(64), index=True, nullable=False)
    source_text     = Column(Text, nullable=False)
    target_lang     = Column(String(10), nullable=False)
    translated_text = Column(Text, nullable=False)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())


class TripTranslation(Base):
    """Pre-generated Spanish / French version of a trip's translatable text,
    produced once at publish time (utils/trip_translation.py) so the public ES/FR
    sites read a stored translation instead of translating on every request.

    Only translatable fields are stored here (as a JSON object in content_json);
    images, packages, slug, coordinates and departures are always read live from
    the Trip row so they can never go stale."""
    __tablename__ = "trip_translations"
    __table_args__ = (UniqueConstraint("trip_id", "language", name="uq_trip_translation_trip_lang"),)

    id           = Column(String, primary_key=True, default=generate_uuid)
    trip_id      = Column(String, ForeignKey("trips.id", ondelete="CASCADE"), nullable=False, index=True)
    language     = Column(String(10), nullable=False)          # ESP, FRA (matches CmsSectionTranslation)
    content_json = Column(Text, nullable=True)                 # {field: translated value}
    source_hash  = Column(String(64), nullable=True)           # sha256 of the English translatable fields
    status       = Column(String(16), nullable=False, default="pending")  # ready | failed | stale | pending
    error        = Column(Text, nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())
    updated_at   = Column(DateTime(timezone=True), onupdate=func.now())


# ════════════════════════════════════════
#  CMS TRANSLATIONS & DECOUPLED FORMS (Trips)
# ════════════════════════════════════════

class CmsSectionTranslation(Base):
    __tablename__ = "cms_section_translations"
    __table_args__ = (UniqueConstraint("section_id", "language", name="uq_cms_section_lang_wt"),)

    id         = Column(String, primary_key=True, default=generate_uuid)
    section_id = Column(String, ForeignKey("cms_sections.id", ondelete="CASCADE"), nullable=False)
    language   = Column(String(10), nullable=False)  # ENG, ESP, FRA
    title      = Column(Text, nullable=True)
    subtitle   = Column(Text, nullable=True)
    body       = Column(Text, nullable=True)
    image_url  = Column(String, nullable=True)

    section = relationship("CmsSection", back_populates="translations")


class CmsSectionItemTranslation(Base):
    __tablename__ = "cms_section_item_translations"
    __table_args__ = (UniqueConstraint("item_id", "language", name="uq_cms_section_item_lang_wt"),)

    id         = Column(String, primary_key=True, default=generate_uuid)
    item_id    = Column(String, ForeignKey("cms_section_items.id", ondelete="CASCADE"), nullable=False)
    language   = Column(String(10), nullable=False)  # ENG, ESP, FRA
    title      = Column(Text, nullable=True)
    subtitle   = Column(Text, nullable=True)
    body       = Column(Text, nullable=True)
    image_url  = Column(String, nullable=True)
    link_url   = Column(String, nullable=True)

    item = relationship("CmsSectionItem", back_populates="translations")


class FormContactField(Base):
    __tablename__ = "form_contact_fields"
    id          = Column(String, primary_key=True, default=generate_uuid)
    name        = Column(String, nullable=False, unique=True)
    label       = Column(String, nullable=False)
    field_type  = Column(String, default="text")
    required    = Column(Boolean, default=False)
    options_json = Column(Text, nullable=True)
    sort_order  = Column(Integer, default=0)

    translations = relationship("FormContactFieldTranslation", back_populates="field", cascade="all, delete-orphan")

    @property
    def options(self):
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


class FormContactFieldTranslation(Base):
    __tablename__ = "form_contact_field_translations"
    __table_args__ = (UniqueConstraint("field_id", "language", name="uq_form_contact_field_trans_lang_wt"),)

    id         = Column(String, primary_key=True, default=generate_uuid)
    field_id   = Column(String, ForeignKey("form_contact_fields.id", ondelete="CASCADE"), nullable=False)
    language   = Column(String(10), nullable=False)
    label      = Column(String(200), nullable=False)
    options_json = Column(Text, nullable=True)

    field = relationship("FormContactField", back_populates="translations")

    @property
    def options(self):
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


class FormNewsletterField(Base):
    __tablename__ = "form_newsletter_fields"
    id          = Column(String, primary_key=True, default=generate_uuid)
    name        = Column(String, nullable=False, unique=True)
    label       = Column(String, nullable=False)
    field_type  = Column(String, default="text")
    required    = Column(Boolean, default=False)
    options_json = Column(Text, nullable=True)
    sort_order  = Column(Integer, default=0)

    translations = relationship("FormNewsletterFieldTranslation", back_populates="field", cascade="all, delete-orphan")

    @property
    def options(self):
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


class FormNewsletterFieldTranslation(Base):
    __tablename__ = "form_newsletter_field_translations"
    __table_args__ = (UniqueConstraint("field_id", "language", name="uq_form_newsletter_field_trans_lang_wt"),)

    id         = Column(String, primary_key=True, default=generate_uuid)
    field_id   = Column(String, ForeignKey("form_newsletter_fields.id", ondelete="CASCADE"), nullable=False)
    language   = Column(String(10), nullable=False)
    label      = Column(String(200), nullable=False)
    options_json = Column(Text, nullable=True)

    field = relationship("FormNewsletterField", back_populates="translations")

    @property
    def options(self):
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


class FormPassportField(Base):
    __tablename__ = "form_passport_fields"

    id           = Column(String, primary_key=True, default=generate_uuid)
    name         = Column(String(100), nullable=False)
    label        = Column(String(200), nullable=False)
    field_type   = Column(String(50), nullable=False, default="text")
    required     = Column(Boolean, default=False)
    options_json = Column(Text, nullable=True)
    sort_order   = Column(Integer, default=0)

    translations = relationship("FormPassportFieldTranslation", back_populates="field", cascade="all, delete-orphan")

    @property
    def options(self):
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


class FormCatalogField(Base):
    """Fields of the Catalog Trip "Get My Budget" popup form (Admin → Content → Forms → Catalog Form).
    field_type "content" is a read-only text block (label = heading, options = lines)."""
    __tablename__ = "form_catalog_fields"

    id           = Column(String, primary_key=True, default=generate_uuid)
    name         = Column(String(100), nullable=False)
    label        = Column(String(200), nullable=False)
    field_type   = Column(String(50), nullable=False, default="text")
    required     = Column(Boolean, default=False)
    options_json = Column(Text, nullable=True)
    sort_order   = Column(Integer, default=0)

    translations = relationship("FormCatalogFieldTranslation", back_populates="field", cascade="all, delete-orphan")

    @property
    def options(self):
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


class FormCatalogFieldTranslation(Base):
    __tablename__ = "form_catalog_field_translations"
    __table_args__ = (UniqueConstraint("field_id", "language", name="uq_form_catalog_field_trans_lang_wt"),)

    id         = Column(String, primary_key=True, default=generate_uuid)
    field_id   = Column(String, ForeignKey("form_catalog_fields.id", ondelete="CASCADE"), nullable=False)
    language   = Column(String(10), nullable=False)
    label      = Column(String(200), nullable=False)
    options_json = Column(Text, nullable=True)

    field = relationship("FormCatalogField", back_populates="translations")

    @property
    def options(self):
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


class FormPassportFieldTranslation(Base):
    __tablename__ = "form_passport_field_translations"
    __table_args__ = (UniqueConstraint("field_id", "language", name="uq_form_passport_field_trans_lang_wt"),)

    id         = Column(String, primary_key=True, default=generate_uuid)
    field_id   = Column(String, ForeignKey("form_passport_fields.id", ondelete="CASCADE"), nullable=False)
    language   = Column(String(10), nullable=False)
    label      = Column(String(200), nullable=False)
    options_json = Column(Text, nullable=True)

    field = relationship("FormPassportField", back_populates="translations")

    @property
    def options(self):
        if not self.options_json:
            return None
        import json
        try:
            return json.loads(self.options_json)
        except (json.JSONDecodeError, TypeError):
            return None


# ════════════════════════════════════════
#  MAKE YOUR OWN TRIP (MOT) MODELS
# ════════════════════════════════════════
class ActivityLevel(str, enum.Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class AddonPricingType(str, enum.Enum):
    PER_PERSON = "PER_PERSON"
    PER_BOOKING = "PER_BOOKING"
    PER_ROOM = "PER_ROOM"
    PER_NIGHT = "PER_NIGHT"


class AddonCategory(str, enum.Enum):
    ROOM_UPGRADE = "ROOM_UPGRADE"
    TRANSFER = "TRANSFER"
    DINNER = "DINNER"
    INSURANCE = "INSURANCE"
    ESIM = "ESIM"
    OTHER = "OTHER"


class MOTTripStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"


class MOTBookingStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    RESERVED = "RESERVED"          # created, awaiting payment
    PAID_DEPOSIT = "PAID_DEPOSIT"  # amount-due-now captured
    FULLY_PAID = "FULLY_PAID"
    CANCELLED = "CANCELLED"


class MOTScheduleStatus(str, enum.Enum):
    PENDING = "PENDING"
    DUE = "DUE"
    PAID = "PAID"
    OVERDUE = "OVERDUE"
    WAIVED = "WAIVED"


# ── The MOT trip is a fully standalone product. It is NOT a `trips` row: it has
#    its own catalogue, its own admin CRUD, its own bookings, payments and ops
#    screens, and never shares a record or a booking with the regular tour
#    catalogue. `trip_id` below is optional provenance only — nothing is derived
#    from it at runtime.
class MOTTripConfig(Base):
    __tablename__ = "mot_trip_configs"

    id                      = Column(String, primary_key=True, default=generate_uuid)
    trip_id                 = Column(String, ForeignKey("trips.id", ondelete="SET NULL"), nullable=True)

    slug                    = Column(String, unique=True, index=True, nullable=False)
    title                   = Column(String(200), nullable=False)
    destination             = Column(String(200), nullable=True)
    country                 = Column(String(120), nullable=True)
    summary                 = Column(Text, nullable=True)          # short intro / description
    hero_image              = Column(String, nullable=True)
    gallery_json            = Column(Text, nullable=True)          # ["url", ...] slideshow
    currency                = Column(String(3), default="EUR")
    status                  = Column(Enum(MOTTripStatus), default=MOTTripStatus.DRAFT)

    min_days                = Column(Integer, default=1)
    starting_price          = Column(Float, default=0.0)           # land price per person
    season_months_json      = Column(Text, nullable=True)          # ["April", "May", ...]
    start_weekdays_json     = Column(Text, nullable=True)          # ["Monday", "Wednesday", ...]
    booking_lead_days       = Column(Integer, default=90)          # min days between today and start (default 90, platform tests 25/11 #2.15)
    min_pax                 = Column(Integer, default=1)
    max_pax                 = Column(Integer, default=20)
    activity_level          = Column(Enum(ActivityLevel), default=ActivityLevel.MEDIUM)
    city_nights_json        = Column(Text, nullable=True)          # [{"city": "Basel", "nights": 2}, ...]

    deposit_per_person      = Column(Float, default=0.0)
    pre_night_price_per_person = Column(Float, default=0.0)         # optional "extra night before the trip" price p.p.
    booking_conditions_json = Column(Text, nullable=True)          # {"lines": [...]}
    cancellation_terms_json = Column(Text, nullable=True)          # {"policy_lines": [...]}
    included_json           = Column(Text, nullable=True)          # ["Guided architectural visits", ...]
    not_included_json       = Column(Text, nullable=True)          # ["International flights", ...]
    transportation          = Column(String(200), nullable=True)   # e.g. "Private Coach", "Flight, Train"
    payment_schedule_template_json = Column(Text, nullable=True)   # [{"name","kind","offset_days","percent"|"amount"}]

    # ── package-level selection: the customer picks one of these on the wizard;
    #    its price replaces `starting_price` as the per-person land base.
    packages_json           = Column(Text, nullable=True)          # [{"id","name","price","description","deposit_amount","min_pax","max_pax"}]
    # ── duration flex: how many nights up/down the customer may extend/reduce,
    #    and the admin-set per-night land rate applied to that delta.
    duration_flex_days      = Column(Integer, default=0)
    extra_night_land_price_per_person = Column(Float, default=0.0)
    # ── flight service fees for "select from recommended flights":
    flight_service_fee      = Column(Float, default=80.0)          # flat processing fee per booking (EUR)
    flight_card_fee_percent = Column(Float, default=2.5)           # % card commission on the selected flight price

    hotels_json             = Column(Text, nullable=True)          # [{"id","city","name","location","price_per_night","currency","rating","image_url"}]
    # ── optional voluntary "Save Carbon CO2" contribution bounds (trip currency):
    co2_min_amount          = Column(Float, default=1.0)
    co2_max_amount          = Column(Float, default=10000.0)

    is_mot_enabled          = Column(Boolean, default=True)
    created_at              = Column(DateTime(timezone=True), server_default=func.now())
    updated_at              = Column(DateTime(timezone=True), onupdate=func.now())

    addons     = relationship("MOTTripAddon", back_populates="config", cascade="all, delete-orphan",
                              order_by="MOTTripAddon.sort_order")
    itinerary  = relationship("MOTItineraryDay", back_populates="config", cascade="all, delete-orphan",
                              order_by="MOTItineraryDay.day_number")
    highlights = relationship("MOTHighlight", back_populates="config", cascade="all, delete-orphan",
                              order_by="MOTHighlight.sort_order")
    translations = relationship("MOTTripTranslation", back_populates="config", cascade="all, delete-orphan")


class MOTTripTranslation(Base):
    """Pre-generated Spanish / French version of an MOT trip's translatable text,
    produced once at publish/save time so the public ES/FR sites read a stored
    translation instead of calling the translation API on every request."""
    __tablename__ = "mot_trip_translations"
    __table_args__ = (UniqueConstraint("config_id", "language", name="uq_mot_trip_translation_config_lang"),)

    id           = Column(String, primary_key=True, default=generate_uuid)
    config_id    = Column(String, ForeignKey("mot_trip_configs.id", ondelete="CASCADE"), nullable=False, index=True)
    language     = Column(String(10), nullable=False)          # ESP, FRA
    content_json = Column(Text, nullable=True)                 # {field: translated value}
    source_hash  = Column(String(64), nullable=True)           # sha256 of English translatable fields
    status       = Column(String(16), nullable=False, default="pending")  # ready | failed | stale | pending
    error        = Column(Text, nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())
    updated_at   = Column(DateTime(timezone=True), onupdate=func.now())

    config = relationship("MOTTripConfig", back_populates="translations")


class MOTItineraryDay(Base):
    __tablename__ = "mot_itinerary_days"

    id         = Column(String, primary_key=True, default=generate_uuid)
    config_id  = Column(String, ForeignKey("mot_trip_configs.id", ondelete="CASCADE"), nullable=False, index=True)
    day_number = Column(Integer, nullable=False, default=1)
    title      = Column(String(200), nullable=True)
    body       = Column(Text, nullable=True)
    image_url  = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    config = relationship("MOTTripConfig", back_populates="itinerary")


class MOTHighlight(Base):
    __tablename__ = "mot_highlights"

    id          = Column(String, primary_key=True, default=generate_uuid)
    config_id   = Column(String, ForeignKey("mot_trip_configs.id", ondelete="CASCADE"), nullable=False, index=True)
    sort_order  = Column(Integer, default=0)
    title       = Column(String(200), nullable=True)
    description = Column(Text, nullable=True)
    image_url   = Column(String, nullable=True)
    created_at  = Column(DateTime(timezone=True), server_default=func.now())

    config = relationship("MOTTripConfig", back_populates="highlights")


class MOTTripAddon(Base):
    __tablename__ = "mot_trip_addons"

    id           = Column(String, primary_key=True, default=generate_uuid)
    config_id    = Column(String, ForeignKey("mot_trip_configs.id", ondelete="CASCADE"), nullable=False, index=True)
    trip_id      = Column(String, ForeignKey("trips.id", ondelete="SET NULL"), nullable=True, index=True)  # legacy, unused
    title        = Column(String(200), nullable=False)
    description  = Column(Text, nullable=True)
    image_url    = Column(String, nullable=True)
    price        = Column(Float, default=0.0)
    currency     = Column(String(3), default="EUR")
    pricing_type = Column(Enum(AddonPricingType), default=AddonPricingType.PER_PERSON)
    category     = Column(Enum(AddonCategory), default=AddonCategory.OTHER)
    is_default   = Column(Boolean, default=False)
    max_quantity = Column(Integer, default=10)
    sort_order   = Column(Integer, default=0)
    is_active    = Column(Boolean, default=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())

    config = relationship("MOTTripConfig", back_populates="addons")


class MOTPriceQuote(Base):
    """Short-lived, server-authoritative quote. The wizard receives a quote_id and
    checkout references it, so hotel / flight / add-on prices are never trusted
    from the client (anti-tamper)."""
    __tablename__ = "mot_price_quotes"

    id           = Column(String, primary_key=True, default=generate_uuid)
    config_id    = Column(String, ForeignKey("mot_trip_configs.id", ondelete="CASCADE"), nullable=False, index=True)
    payload_json = Column(Text, nullable=False)   # full inputs + breakdown + schedule
    created_at   = Column(DateTime(timezone=True), server_default=func.now())
    expires_at   = Column(DateTime(timezone=True), nullable=True)


class MOTBooking(Base):
    __tablename__ = "mot_bookings"

    id                     = Column(String, primary_key=True, default=generate_uuid)
    # MOT-XXXXXX, unique when set (uq_we_travel_mot_bookings_reference, 02/12).
    reference              = Column(String, index=True, nullable=True)
    config_id              = Column(String, ForeignKey("mot_trip_configs.id", ondelete="SET NULL"), nullable=True, index=True)
    quote_id               = Column(String, ForeignKey("mot_price_quotes.id", ondelete="SET NULL"), nullable=True)
    # legacy nullable links kept only so the flights engine FK still resolves;
    # a MOT booking is NEVER promoted to a `bookings` row.
    trip_id                = Column(String, ForeignKey("trips.id", ondelete="SET NULL"), nullable=True)
    booking_id             = Column(String, ForeignKey("bookings.id", ondelete="SET NULL"), nullable=True)
    user_id                = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    customer_name          = Column(String(200), nullable=True)
    customer_email         = Column(String(200), nullable=True)
    customer_phone         = Column(String(60), nullable=True)
    source_language        = Column(String(16), nullable=True)

    start_date             = Column(DateTime(timezone=True), nullable=False)
    end_date               = Column(DateTime(timezone=True), nullable=False)
    num_pax                = Column(Integer, nullable=False, default=1)
    room_selection_json    = Column(Text, nullable=True)
    passenger_details_json = Column(Text, nullable=True)
    pre_night_stay_json    = Column(Text, nullable=True)
    selected_hotels_json   = Column(Text, nullable=True)
    selected_addons_json   = Column(Text, nullable=True)
    selected_flights_json  = Column(Text, nullable=True)
    price_breakdown_json   = Column(Text, nullable=True)

    land_price             = Column(Float, default=0.0)
    hotels_price           = Column(Float, default=0.0)
    flights_price          = Column(Float, default=0.0)
    flight_fees_amount     = Column(Float, default=0.0)          # Flight Service Fee (€80 × flight passengers); card fee is in price_breakdown_json
    addons_price           = Column(Float, default=0.0)
    pre_night_price        = Column(Float, default=0.0)
    duration_adjust_nights = Column(Integer, default=0)          # +/- nights the customer flexed
    duration_adjust_amount = Column(Float, default=0.0)          # land price delta from the flex
    co2_offset_amount      = Column(Float, default=0.0)          # voluntary "Save Carbon CO2" contribution (in grand_total)
    deposit_amount         = Column(Float, default=0.0)
    discount_code          = Column(String, nullable=True)
    promotion_password     = Column(String, nullable=True)
    discount_amount        = Column(Float, default=0.0)
    grand_total            = Column(Float, default=0.0)
    due_now                = Column(Float, nullable=False, default=0.0)
    paid_amount            = Column(Float, default=0.0)
    pending_balance        = Column(Float, nullable=False, default=0.0)
    currency               = Column(String(3), default="EUR")

    selected_package_json  = Column(Text, nullable=True)         # {"id","name","price",...} chosen package
    flight_needed          = Column(Boolean, default=False)
    flight_mode            = Column(String, nullable=True)       # own / recommended / arrange
    flight_notes           = Column(Text, nullable=True)

    status                 = Column(Enum(MOTBookingStatus), default=MOTBookingStatus.DRAFT)
    payment_status         = Column(String, default="pending")   # pending / deposit_paid / paid / failed
    # ── operator confirmation: every MOT booking lands as "pending" and is only
    #    live once an admin approves it (customer sees "subject to confirmation").
    approval_status        = Column(String, default="pending")   # pending / approved / declined
    approved_at            = Column(DateTime(timezone=True), nullable=True)
    admin_note             = Column(Text, nullable=True)
    # ── how the customer chose to pay the balance:
    payment_plan           = Column(String, default="deposit")   # deposit / full
    # ── automatic collection of the remaining installments (card only). The card
    #    is saved off-session at deposit time; a scheduled job charges each row.
    auto_charge_enabled    = Column(Boolean, default=False)
    auto_charge_consent_at = Column(DateTime(timezone=True), nullable=True)
    stripe_customer_id     = Column(String, nullable=True)
    stripe_payment_method_id = Column(String, nullable=True)
    stripe_payment_intent_id = Column(String, nullable=True)
    stripe_session_id      = Column(String, nullable=True)       # legacy
    # which gateway stripe_payment_intent_id refers to: None (legacy Stripe/PayPal)
    # or "globalpay_openbanking" (Bank Transfer → pay by bank).
    payment_provider       = Column(String, nullable=True)
    # ── Form fields 01/12: checkout fields with their own columns ──
    payment_method         = Column(String(30), nullable=True)    # paypal / bank / openbank
    billing_name           = Column(String(200), nullable=True)
    billing_vat_number     = Column(String(60), nullable=True)
    billing_street         = Column(String(200), nullable=True)
    billing_number         = Column(String(30), nullable=True)
    billing_floor          = Column(String(60), nullable=True)
    billing_postal_code    = Column(String(20), nullable=True)
    billing_city           = Column(String(120), nullable=True)
    billing_province       = Column(String(120), nullable=True)
    billing_country        = Column(String(120), nullable=True)
    terms_accepted_at      = Column(DateTime(timezone=True), nullable=True)
    privacy_consent_at     = Column(DateTime(timezone=True), nullable=True)
    newsletter_opt_in      = Column(Boolean, nullable=True)

    created_at             = Column(DateTime(timezone=True), server_default=func.now())
    updated_at             = Column(DateTime(timezone=True), onupdate=func.now())

    config      = relationship("MOTTripConfig")
    user        = relationship("User")
    schedule    = relationship("MOTPaymentSchedule", back_populates="mot_booking",
                               cascade="all, delete-orphan", order_by="MOTPaymentSchedule.sort_order")
    addon_lines = relationship("MOTBookingAddon", back_populates="mot_booking", cascade="all, delete-orphan")
    passengers  = relationship("MOTBookingPassenger", back_populates="mot_booking",
                               cascade="all, delete-orphan", order_by="MOTBookingPassenger.sort_order")


class MOTBookingPassenger(Base):
    """One traveller of a Make-Your-Own-Trip booking, one column per checkout
    field (form fields 01/12). passenger_details_json keeps the same data for
    older readers."""
    __tablename__ = "mot_booking_passengers"

    id              = Column(String, primary_key=True, default=generate_uuid)
    mot_booking_id  = Column(String, ForeignKey("mot_bookings.id", ondelete="CASCADE"), nullable=False, index=True)
    sort_order      = Column(Integer, default=0)
    is_lead         = Column(Boolean, default=False)
    first_name      = Column(String(100), nullable=False)
    last_name       = Column(String(100), nullable=False)
    email           = Column(String(255), nullable=True)
    phone           = Column(String(60), nullable=True)
    passport_number = Column(String(40), nullable=True)
    date_of_birth   = Column(Date, nullable=True)
    nationality     = Column(String(120), nullable=True)
    address_street  = Column(String(200), nullable=True)
    address_number  = Column(String(30), nullable=True)
    address_floor   = Column(String(60), nullable=True)
    postal_code     = Column(String(20), nullable=True)
    city            = Column(String(120), nullable=True)
    province        = Column(String(120), nullable=True)
    country         = Column(String(120), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())

    mot_booking = relationship("MOTBooking", back_populates="passengers")


class MOTBookingAddon(Base):
    __tablename__ = "mot_booking_addons"

    id             = Column(String, primary_key=True, default=generate_uuid)
    mot_booking_id = Column(String, ForeignKey("mot_bookings.id", ondelete="CASCADE"), nullable=False, index=True)
    addon_id       = Column(String, nullable=True)
    title          = Column(String(200), nullable=True)
    unit_price     = Column(Float, default=0.0)
    pricing_type   = Column(String(20), default="PER_PERSON")
    quantity       = Column(Integer, default=1)
    line_total     = Column(Float, default=0.0)

    mot_booking = relationship("MOTBooking", back_populates="addon_lines")


class MOTPaymentSchedule(Base):
    __tablename__ = "mot_payment_schedules"

    id             = Column(String, primary_key=True, default=generate_uuid)
    mot_booking_id = Column(String, ForeignKey("mot_bookings.id", ondelete="CASCADE"), nullable=False, index=True)
    sort_order     = Column(Integer, default=0)
    name           = Column(String(120), nullable=True)
    kind           = Column(String(20), default="installment")   # deposit / at_reservation / installment / final
    due_date       = Column(Date, nullable=True)
    amount         = Column(Float, default=0.0)
    currency       = Column(String(3), default="EUR")
    status         = Column(Enum(MOTScheduleStatus), default=MOTScheduleStatus.PENDING)
    stripe_payment_intent_id = Column(String, nullable=True)
    paid_at        = Column(DateTime(timezone=True), nullable=True)
    reminder_sent_at = Column(DateTime(timezone=True), nullable=True)

    mot_booking = relationship("MOTBooking", back_populates="schedule")


# ════════════════════════════════════════
#  FLIGHTS  (Aramix / Servivuelo SOAP engine)
# ════════════════════════════════════════
#  Clean application-level model. No raw SOAP/XML is ever stored in a business
#  column — every ID that must survive between web-service calls has its own
#  field, and `flight_booking_events` is the audit trail. Links back to a priced
#  trip / booking / MOT booking are all nullable, so nothing existing changes.
class FlightSearchType(str, enum.Enum):
    ONEWAY = "ONEWAY"
    RETURN = "RETURN"
    MULTI = "MULTI"
    CALENDAR = "CALENDAR"


class FlightProviderEnum(str, enum.Enum):
    AMADEUS = "amadeus"
    NDC = "ndc"
    LOWCOST = "lowcost"


class FlightBookingStateEnum(str, enum.Enum):
    DRAFT = "DRAFT"
    CREATED = "CREATED"
    PRICE_CHANGED = "PRICE_CHANGED"          # W001_DIFFEMB — waiting for explicit accept
    MARKED_TO_TICKETING = "MARKED_TO_TICKETING"
    TICKETED = "TICKETED"
    PENDING = "PENDING"                      # LowCost LCP — do not rebook
    CANCELLED = "CANCELLED"
    TICKETS_CANCELLED = "TICKETS_CANCELLED"
    FAILED = "FAILED"


class FlightSearch(Base):
    __tablename__ = "flight_searches"

    id               = Column(String, primary_key=True, default=generate_uuid)
    request_id       = Column(String, index=True, nullable=True)   # Aramix RequestID
    search_type      = Column(Enum(FlightSearchType), default=FlightSearchType.RETURN)
    origin           = Column(String(8), nullable=True)
    destination      = Column(String(8), nullable=True)
    segments_json    = Column(Text, nullable=True)
    pax_json         = Column(Text, nullable=True)
    include_lowcost  = Column(Boolean, default=False)
    include_ndc      = Column(String(12), default="SinNDC")
    trip_id          = Column(String, ForeignKey("trips.id", ondelete="SET NULL"), nullable=True)
    created_by       = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at       = Column(DateTime(timezone=True), server_default=func.now())
    expires_at       = Column(DateTime(timezone=True), nullable=True)

    offers = relationship("FlightOffer", back_populates="search", cascade="all, delete-orphan")


class FlightOffer(Base):
    __tablename__ = "flight_offers"

    id                       = Column(String, primary_key=True, default=generate_uuid)
    search_id                = Column(String, ForeignKey("flight_searches.id", ondelete="CASCADE"), nullable=False)
    request_id               = Column(String, index=True, nullable=True)
    pricing_group_id         = Column(String, nullable=True)
    pricing_group_option_id  = Column(String, nullable=True)
    itinerary_ids_json       = Column(Text, nullable=True)
    marketing_carrier        = Column(String(8), nullable=True)
    provider                 = Column(Enum(FlightProviderEnum), default=FlightProviderEnum.AMADEUS)
    fare_type                = Column(String(40), nullable=True)
    is_fare_families         = Column(Boolean, default=False)
    is_resident_destination  = Column(Boolean, default=False)
    mandatory_tsa            = Column(Boolean, default=False)
    transit_usa              = Column(Boolean, default=False)
    total_amount             = Column(Float, nullable=True)
    total_agency_amount      = Column(Float, nullable=True)
    currency                 = Column(String(3), default="EUR")
    taxes_json               = Column(Text, nullable=True)
    baggage_json             = Column(Text, nullable=True)
    segments_json            = Column(Text, nullable=True)      # clean, human-readable
    available_seats          = Column(Integer, nullable=True)   # AvailableSeats from Aramix AirAvailRS
    # Stable identity of the physical flight+fare (carrier/flight-number/departure/fare),
    # NOT of this DB row — every search mints a fresh `id`, so two users searching the
    # same route at the same time get two different offer rows for the same real seat.
    # Seat-locking/aggregation must key off this, not off `id`.
    flight_identity_key      = Column(String, index=True, nullable=True)
    ticket_issue_date_limit  = Column(DateTime(timezone=True), nullable=True)
    created_at               = Column(DateTime(timezone=True), server_default=func.now())

    search   = relationship("FlightSearch", back_populates="offers")
    bookings = relationship("FlightBooking", back_populates="offer")


class FlightBooking(Base):
    __tablename__ = "flight_bookings"

    id                             = Column(String, primary_key=True, default=generate_uuid)
    offer_id                       = Column(String, ForeignKey("flight_offers.id", ondelete="SET NULL"), nullable=True)
    search_id                      = Column(String, ForeignKey("flight_searches.id", ondelete="SET NULL"), nullable=True)
    aramix_booking_id              = Column(String, index=True, nullable=True)   # BookingID / IdAereoReserva
    booking_reference              = Column(String, index=True, nullable=True)   # locator / PNR
    provider                       = Column(Enum(FlightProviderEnum), default=FlightProviderEnum.AMADEUS)
    state                          = Column(Enum(FlightBookingStateEnum), default=FlightBookingStateEnum.DRAFT)
    travelfusion_status            = Column(String(4), nullable=True)            # LCE / LCC / LCP
    amount_total                   = Column(Float, nullable=True)
    amount_agency                  = Column(Float, nullable=True)
    currency                       = Column(String(3), default="EUR")
    amount_difference              = Column(Float, nullable=True)                # W001 / DiferencialRealExistente
    payment_form                   = Column(String(8), default="SAL")
    precheck_id                    = Column(String, nullable=True)               # PreCheckNDCID / LowCostPreReserveID
    luggage_request_id             = Column(String, nullable=True)
    fare_families_request_id       = Column(String, nullable=True)
    fare_families_description_json = Column(Text, nullable=True)
    ticket_issue_date_limit        = Column(DateTime(timezone=True), nullable=True)
    is_resident                    = Column(Boolean, default=False)
    trip_id                        = Column(String, ForeignKey("trips.id", ondelete="SET NULL"), nullable=True)
    we_travel_booking_id           = Column(String, ForeignKey("bookings.id", ondelete="SET NULL"), nullable=True)
    mot_booking_id                 = Column(String, ForeignKey("mot_bookings.id", ondelete="SET NULL"), nullable=True)
    last_error_code                = Column(String(24), nullable=True)
    last_error_message             = Column(Text, nullable=True)
    created_by                     = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at                     = Column(DateTime(timezone=True), server_default=func.now())
    updated_at                     = Column(DateTime(timezone=True), onupdate=func.now())

    offer     = relationship("FlightOffer", back_populates="bookings")
    travelers = relationship("FlightTraveler", back_populates="booking", cascade="all, delete-orphan")
    segments  = relationship("FlightSegment", back_populates="booking", cascade="all, delete-orphan")
    events    = relationship("FlightBookingEvent", back_populates="booking", cascade="all, delete-orphan")


class FlightTraveler(Base):
    __tablename__ = "flight_travelers"

    id                     = Column(String, primary_key=True, default=generate_uuid)
    flight_booking_id      = Column(String, ForeignKey("flight_bookings.id", ondelete="CASCADE"), nullable=False)
    traveler_id            = Column(Integer, nullable=True)     # 1..n, matches Aramix TravelerID
    type                   = Column(String(12), nullable=True)  # ADT / CHD / INF (or SOAP words)
    title                  = Column(String(8), nullable=True)
    first_name             = Column(String(100), nullable=True)
    last_name              = Column(String(100), nullable=True)
    document_type          = Column(String(16), nullable=True)
    document_number        = Column(String(40), nullable=True)
    birth_date             = Column(String(10), nullable=True)
    email                  = Column(String(200), nullable=True)
    phone                  = Column(String(60), nullable=True)   # Type|IntlCode|AreaCode|Number|Ext
    is_resident            = Column(Boolean, default=False)
    resident_document_type = Column(String(16), nullable=True)
    resident_city_code     = Column(String(16), nullable=True)
    tsa_data_json          = Column(Text, nullable=True)
    baggage_selection_json = Column(Text, nullable=True)
    ticket_number          = Column(String(40), nullable=True)
    ticket_amount          = Column(Float, nullable=True)
    tax_amount             = Column(Float, nullable=True)
    fee_amount             = Column(Float, nullable=True)

    booking = relationship("FlightBooking", back_populates="travelers")


class FlightSegment(Base):
    __tablename__ = "flight_segments"

    id                 = Column(String, primary_key=True, default=generate_uuid)
    flight_booking_id  = Column(String, ForeignKey("flight_bookings.id", ondelete="CASCADE"), nullable=False)
    segment_number     = Column(Integer, nullable=True)
    origin             = Column(String(8), nullable=True)
    destination        = Column(String(8), nullable=True)
    departure_dt       = Column(DateTime(timezone=True), nullable=True)
    arrival_dt         = Column(DateTime(timezone=True), nullable=True)
    marketing_carrier  = Column(String(8), nullable=True)
    operating_carrier  = Column(String(8), nullable=True)
    flight_number      = Column(String(12), nullable=True)
    cabin_class        = Column(String(8), nullable=True)
    cabin_type         = Column(String(24), nullable=True)
    fare_code          = Column(String(24), nullable=True)
    legs_json          = Column(Text, nullable=True)          # incl. technical stops

    booking = relationship("FlightBooking", back_populates="segments")


class FlightBookingEvent(Base):
    __tablename__ = "flight_booking_events"

    id                 = Column(String, primary_key=True, default=generate_uuid)
    flight_booking_id  = Column(String, ForeignKey("flight_bookings.id", ondelete="CASCADE"), nullable=True)
    method             = Column(String(48), nullable=False)   # AirBookingCreate ...
    request_id         = Column(String, nullable=True)
    direction          = Column(String(8), default="call")
    ok                 = Column(Boolean, default=True)
    warnings_json      = Column(Text, nullable=True)
    error_code         = Column(String(24), nullable=True)
    error_message      = Column(Text, nullable=True)
    created_at         = Column(DateTime(timezone=True), server_default=func.now())

    booking = relationship("FlightBooking", back_populates="events")



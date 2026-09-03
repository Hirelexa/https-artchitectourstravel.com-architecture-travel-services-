from sqlalchemy import Column, String, Integer, Float, Boolean, ForeignKey, DateTime, Text, Enum, UniqueConstraint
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
    email          = Column(String, index=True)
    phone          = Column(String, nullable=True)
    landline_phone = Column(String, nullable=True)
    status         = Column(Enum(ContactStatus), default=ContactStatus.LEAD)
    source         = Column(String, nullable=True)
    company        = Column(String, nullable=True)
    job_title      = Column(String, nullable=True)
    address        = Column(Text, nullable=True)
    description    = Column(Text, nullable=True)
    created_at     = Column(DateTime(timezone=True), server_default=func.now())
    updated_at     = Column(DateTime(timezone=True), onupdate=func.now())

    opportunities = relationship("Opportunity", back_populates="contact")
    notes         = relationship("Note", back_populates="contact")
    crm_tasks     = relationship("CRMTask", back_populates="contact")
    activity_logs = relationship("ActivityLog", back_populates="contact")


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

    contact = relationship("Contact", back_populates="crm_tasks")


class ActivityLog(Base):
    __tablename__ = "activity_logs"
    id          = Column(String, primary_key=True, default=generate_uuid)
    contact_id  = Column(String, ForeignKey("contacts.id"))
    type        = Column(String)
    description = Column(Text)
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
    created_at     = Column(DateTime(timezone=True), server_default=func.now())
    updated_at     = Column(DateTime(timezone=True), onupdate=func.now())

    destination_rel = relationship("Destination", back_populates="trips")
    packages        = relationship("TripPackage", back_populates="trip", cascade="all, delete")
    tasks           = relationship("ParticipantTask", back_populates="trip", cascade="all, delete")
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
    created_at   = Column(DateTime(timezone=True), server_default=func.now())

    tour         = relationship("Tour", back_populates="bookings")
    customer     = relationship("User")
    package      = relationship("TripPackage")
    participants = relationship("BookingParticipant", back_populates="booking", cascade="all, delete")
    payments     = relationship("Payment", back_populates="booking")
    invoice      = relationship("Invoice", back_populates="booking", uselist=False)
    discount     = relationship("Discount", back_populates="bookings")


class BookingParticipant(Base):
    __tablename__ = "booking_participants"
    id              = Column(String, primary_key=True, default=generate_uuid)
    booking_id      = Column(String, ForeignKey("bookings.id"))
    first_name      = Column(String)
    last_name       = Column(String)
    passport_number = Column(String, nullable=True)
    dob             = Column(DateTime(timezone=True), nullable=True)
    nationality     = Column(String, nullable=True)
    email           = Column(String, nullable=True)
    phone           = Column(String, nullable=True)
    # JSON-encoded string: {"addons": [...], "insurance": {...}, "esim": {...}, "dietary": "..."}
    extra_data      = Column(Text, nullable=True)

    booking = relationship("Booking", back_populates="participants")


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
    idempotency_key            = Column(String, nullable=True, index=True)
    customer_name              = Column(String, nullable=True)
    customer_email             = Column(String, nullable=True)
    raw_metadata               = Column(Text, nullable=True)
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
    access_token   = Column(Text, nullable=True)
    refresh_token  = Column(Text, nullable=True)
    is_connected   = Column(Boolean, default=False)
    sync_enabled   = Column(Boolean, default=False)
    last_synced_at = Column(DateTime(timezone=True), nullable=True)
    created_at     = Column(DateTime(timezone=True), server_default=func.now())
    updated_at     = Column(DateTime(timezone=True), onupdate=func.now())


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

    fields = relationship("CmsFormField", back_populates="form", order_by="CmsFormField.sort_order", cascade="all, delete-orphan")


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





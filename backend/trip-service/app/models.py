import uuid
from sqlalchemy import Column, String, Integer, Float, Text, DateTime, Boolean, ForeignKey, Date
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from backend.database import Base


# Note: class names are prefixed with "Trip"/scoped uniquely because SQLAlchemy's
# declarative registry is shared across all microservices on the same `Base` — a
# plain `Trip` or `Booking` class name would collide with catalogue-service.models.Trip
# and booking-service.models.Booking respectively.

class TripListing(Base):
    __tablename__ = "trips"
    __table_args__ = {"schema": "trip"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    slug = Column(String, unique=True, index=True, nullable=False)
    destination = Column(String, nullable=False)
    country = Column(String, nullable=False)
    region = Column(String, nullable=True, index=True)  # e.g. "europe", "asia" - used for filtering only
    image_url = Column(String, nullable=False)
    month = Column(String, nullable=False)
    dates = Column(String, nullable=False)
    price = Column(String, nullable=False)
    status = Column(String, nullable=False)  # "Open", "Completed", "Sold out"
    duration = Column(String, nullable=True)
    map_x = Column(Float, nullable=True)
    map_y = Column(Float, nullable=True)
    wetravel_uuid = Column(String, nullable=True)  # third-party WeTravel.com draft trip UUID (unrelated to we_travel_service)
    we_travel_trip_id = Column(String, nullable=True, unique=True, index=True)  # backend/we_travel_service Trip.id this listing mirrors
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    detail = relationship("TripDetail", back_populates="trip", uselist=False, cascade="all, delete-orphan")
    program_days = relationship("TripProgramDay", back_populates="trip", cascade="all, delete-orphan", order_by="TripProgramDay.sort_order")
    list_items = relationship("TripListItem", back_populates="trip", cascade="all, delete-orphan", order_by="TripListItem.sort_order")
    trip_bookings = relationship("TripBooking", back_populates="trip", cascade="all, delete-orphan")


class TripDetail(Base):
    __tablename__ = "trip_details"
    __table_args__ = {"schema": "trip"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trip_id = Column(UUID(as_uuid=True), ForeignKey("trip.trips.id", ondelete="CASCADE"), unique=True, nullable=False)
    intro = Column(Text, nullable=False)
    participants = Column(String, nullable=False)
    highlights_tag = Column(String, nullable=False)

    trip = relationship("TripListing", back_populates="detail")


class TripProgramDay(Base):
    __tablename__ = "trip_program_days"
    __table_args__ = {"schema": "trip"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trip_id = Column(UUID(as_uuid=True), ForeignKey("trip.trips.id", ondelete="CASCADE"), nullable=False)
    date = Column(String, nullable=False)
    title = Column(String, nullable=False)
    body = Column(Text, nullable=False)
    sort_order = Column(Integer, nullable=False, default=0)

    trip = relationship("TripListing", back_populates="program_days")


# Categories used for the TripListItem.category enum-like field
LIST_ITEM_CATEGORIES = (
    "highlights",
    "hotels",
    "bookingConditions",
    "cancellation",
    "included",
    "notIncluded",
    "addons",
)


class TripListItem(Base):
    __tablename__ = "trip_list_items"
    __table_args__ = {"schema": "trip"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trip_id = Column(UUID(as_uuid=True), ForeignKey("trip.trips.id", ondelete="CASCADE"), nullable=False)
    category = Column(String, nullable=False)
    body = Column(Text, nullable=False)
    sort_order = Column(Integer, nullable=False, default=0)

    trip = relationship("TripListing", back_populates="list_items")


class TripBooking(Base):
    __tablename__ = "bookings"
    __table_args__ = {"schema": "trip"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trip_id = Column(UUID(as_uuid=True), ForeignKey("trip.trips.id", ondelete="RESTRICT"), nullable=False)
    full_name = Column(String, nullable=False)
    email = Column(String, nullable=False)
    phone = Column(String, nullable=False)
    travelers = Column(Integer, nullable=False)
    payment_method = Column(String, nullable=False)  # "card" or "bank"
    payment_token = Column(String, nullable=True)  # tokenized reference from payment provider, never raw card/bank data
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    trip = relationship("TripListing", back_populates="trip_bookings")


class TripInquiry(Base):
    __tablename__ = "inquiries"
    __table_args__ = {"schema": "trip"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    first_name = Column(String, nullable=False)
    last_name = Column(String, nullable=False)
    # Unique 02/12: one Club application per email — partial unique index
    # uq_trip_inquiries_club_email_ci on lower(btrim(email)) WHERE the inquiry
    # is a club application (unique_constraints_021226.py). Every other inquiry
    # type may repeat for the same email.
    email = Column(String, nullable=False)
    # Nullable in the database since 02/11 (email-gated PDF leads have no
    # phone; main.py drops the NOT NULL) — the model now says so too.
    phone = Column(String, nullable=True)
    destination = Column(String, nullable=True)
    group_size = Column(Integer, nullable=True)
    inquiry_type = Column(String, nullable=False)
    message = Column(Text, nullable=False)
    language = Column(String, nullable=False)
    subscribe_newsletter = Column(Boolean, nullable=False, default=False)
    # New inquiries default to the CRM lifecycle vocabulary ("New"); the
    # legacy received/in_review/responded/closed values remain valid for
    # existing rows — see schemas.VALID_INQUIRY_STATUSES.
    status = Column(String, nullable=False, default="New", server_default="received")
    interests = Column(String, nullable=True)
    country = Column(String, nullable=True)
    favorite_destinations = Column(String, nullable=True)
    # Client feedback 23/11 §4: Tours-site contact form fields that used to be
    # only embedded in the message text. `city` = the city the visitor wants
    # to visit (the new "City" field).
    city = Column(String, nullable=True)
    preferred_date = Column(Date, nullable=True)
    package_type = Column(String, nullable=True)
    duration = Column(String, nullable=True)
    # Admin-added custom form fields that don't map to a fixed column above,
    # so the CMS form builder can add fields without a migration each time.
    extra_fields = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=True)
    # Soft link to a we_travel.users.id admin/staff member handling this inquiry.
    assigned_user_id = Column(String, nullable=True)
    # Where this inquiry came from (e.g. "Trips Portal Inquiry", "Trips Portal Newsletter") —
    # distinct from inquiry_type (what they're asking about).
    source = Column(String, nullable=True)
    # Soft link to brevo.contacts.id (cross-service — see identity.py's
    # resolve_or_create_contact()) so a Contact's detail view can show
    # inquiries from them.
    brevo_contact_id = Column(String, nullable=True)
    # ── Form fields 01/12 ("every form field has its own DB column") ──
    # Structured address (city / country above), personal and business data
    # the forms (or admin-added CMS fields with these keys) can collect.
    address_street = Column(String(200), nullable=True)
    address_number = Column(String(30), nullable=True)
    address_floor = Column(String(60), nullable=True)
    postal_code = Column(String(20), nullable=True)
    province = Column(String(120), nullable=True)
    date_of_birth = Column(Date, nullable=True)
    nationality = Column(String(120), nullable=True)
    passport_number = Column(String(40), nullable=True)
    vat_number = Column(String(60), nullable=True)
    company = Column(String(200), nullable=True)
    profession = Column(String(120), nullable=True)
    # GDPR: the form's privacy-policy checkbox (NULL = older client, not captured).
    privacy_consent = Column(Boolean, nullable=True)
    privacy_consent_at = Column(DateTime(timezone=True), nullable=True)


class NewsletterSubscription(Base):
    __tablename__ = "newsletter_subscriptions"
    __table_args__ = {"schema": "trip"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Unique as typed (ix_trip_newsletter_subscriptions_email) AND, since
    # 02/12, ignoring case/blanks (uq_trip_newsletter_email_ci, created by
    # unique_constraints_021226.py): one subscription per email.
    email = Column(String, unique=True, index=True, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Form fields 01/12: who subscribed, in which language, from which form.
    first_name = Column(String(120), nullable=True)
    last_name = Column(String(120), nullable=True)
    language = Column(String(60), nullable=True)
    source = Column(String(80), nullable=True)
    consent_at = Column(DateTime(timezone=True), nullable=True)


class TripSiteStats(Base):
    __tablename__ = "site_stats"
    __table_args__ = {"schema": "we_travel"}

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    countries_visited = Column(String, nullable=True)
    clients_per_year = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

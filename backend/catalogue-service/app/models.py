import uuid
from sqlalchemy import Column, String, Integer, Float, Date, DateTime, ForeignKey, JSON, Boolean
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from backend.database import Base

class Destination(Base):
    __tablename__ = "destinations"
    __table_args__ = {"schema": "catalogue"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, unique=True, nullable=False)
    slug = Column(String, unique=True, index=True, nullable=False)
    country = Column(String, nullable=False)
    description = Column(String, nullable=True)
    image_url = Column(String, nullable=True)
    images = Column(JSON, nullable=True, default=list)

    trips = relationship("Trip", back_populates="destination", cascade="all, delete-orphan")

class Trip(Base):
    __tablename__ = "trips"
    __table_args__ = {"schema": "catalogue"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    destination_id = Column(UUID(as_uuid=True), ForeignKey("catalogue.destinations.id", ondelete="RESTRICT"), nullable=False)
    title = Column(String, nullable=False)
    slug = Column(String, unique=True, index=True, nullable=False)
    description = Column(String, nullable=True)
    duration_days = Column(Integer, nullable=False)
    itinerary = Column(JSON, nullable=True) # list of daily activities
    inclusions = Column(JSON, nullable=True) # list of included items
    exclusions = Column(JSON, nullable=True) # list of excluded items
    difficulty_level = Column(String, nullable=True) # e.g. "easy", "moderate", "challenging"
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    destination = relationship("Destination", back_populates="trips")
    departures = relationship("Departure", back_populates="trip", cascade="all, delete-orphan")
    addons = relationship("Addon", back_populates="trip", cascade="all, delete-orphan")

class Departure(Base):
    __tablename__ = "departures"
    __table_args__ = {"schema": "catalogue"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trip_id = Column(UUID(as_uuid=True), ForeignKey("catalogue.trips.id", ondelete="CASCADE"), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    base_price = Column(Float, nullable=False)
    deposit_amount = Column(Float, nullable=False)
    max_slots = Column(Integer, nullable=False)
    booked_slots = Column(Integer, default=0, nullable=False)
    status = Column(String, default="active", nullable=False) # e.g. "active", "cancelled", "sold_out"

    trip = relationship("Trip", back_populates="departures")
    pricing_rules = relationship("PricingRule", back_populates="departure", cascade="all, delete-orphan")

class PricingRule(Base):
    __tablename__ = "pricing_rules"
    __table_args__ = {"schema": "catalogue"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    departure_id = Column(UUID(as_uuid=True), ForeignKey("catalogue.departures.id", ondelete="CASCADE"), nullable=False)
    name = Column(String, nullable=False)
    adjustment_type = Column(String, nullable=False) # e.g. "discount_percent", "surcharge_fixed"
    adjustment_value = Column(Float, nullable=False)
    valid_from = Column(DateTime(timezone=True), nullable=False)
    valid_to = Column(DateTime(timezone=True), nullable=False)

    departure = relationship("Departure", back_populates="pricing_rules")

class Addon(Base):
    __tablename__ = "addons"
    __table_args__ = {"schema": "catalogue"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trip_id = Column(UUID(as_uuid=True), ForeignKey("catalogue.trips.id", ondelete="CASCADE"), nullable=False)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    price = Column(Float, nullable=False)
    is_per_day = Column(Boolean, default=False, nullable=False)

    trip = relationship("Trip", back_populates="addons")

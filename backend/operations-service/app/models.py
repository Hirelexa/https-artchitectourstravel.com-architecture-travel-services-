import uuid
from sqlalchemy import Column, String, Float, DateTime, ForeignKey, Text, Boolean
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from backend.database import Base

class Guide(Base):
    __tablename__ = "guides"
    __table_args__ = {"schema": "operations"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), unique=True, nullable=False) # References auth.users.id
    first_name = Column(String, nullable=False)
    last_name = Column(String, nullable=False)
    email = Column(String, nullable=False)
    phone = Column(String, nullable=True)
    bio = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)

    assignments = relationship("Assignment", back_populates="guide", cascade="all, delete-orphan")

class Supplier(Base):
    __tablename__ = "suppliers"
    __table_args__ = {"schema": "operations"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_name = Column(String, index=True, nullable=False)
    contact_name = Column(String, nullable=False)
    email = Column(String, nullable=False)
    phone = Column(String, nullable=True)
    address = Column(Text, nullable=True)
    service_type = Column(String, nullable=False) # e.g. "hotel", "transport"

    services = relationship("SupplierService", back_populates="supplier", cascade="all, delete-orphan")

class SupplierService(Base):
    __tablename__ = "supplier_services"
    __table_args__ = {"schema": "operations"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    supplier_id = Column(UUID(as_uuid=True), ForeignKey("operations.suppliers.id", ondelete="CASCADE"), nullable=False)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    unit_cost = Column(Float, nullable=False)
    currency = Column(String, default="USD", nullable=False)

    supplier = relationship("Supplier", back_populates="services")

class Assignment(Base):
    __tablename__ = "assignments"
    __table_args__ = {"schema": "operations"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guide_id = Column(UUID(as_uuid=True), ForeignKey("operations.guides.id", ondelete="CASCADE"), nullable=False)
    departure_id = Column(UUID(as_uuid=True), index=True, nullable=False) # References catalogue departure ID
    status = Column(String, default="assigned", nullable=False) # assigned, accepted, declined
    assigned_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    response_at = Column(DateTime(timezone=True), nullable=True)
    notes = Column(Text, nullable=True)

    guide = relationship("Guide", back_populates="assignments")

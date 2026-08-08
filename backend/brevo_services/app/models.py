from typing import Optional
from sqlalchemy import (
    Column, String, Text, Boolean, DateTime, ForeignKey, JSON, Enum,
    UniqueConstraint, Integer,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import uuid
import enum

from .db_config import Base


def generate_uuid():
    return str(uuid.uuid4())


def pg_enum(py_enum_cls, pg_name: str):
    """Postgres ENUM types are database-global by name, so every brevo_services
    enum gets an explicit "brevo_"-prefixed name (and lives in the "brevo"
    schema) to avoid colliding with same-named-by-default enum types other
    services create (e.g. a plain Enum(ContactStatus) would otherwise share
    the "contactstatus" type name/labels with we_travel_service's own
    ContactStatus enum)."""
    return Enum(
        py_enum_cls,
        name=pg_name,
        schema="brevo",
        values_callable=lambda x: [e.value for e in x],
    )


# ════════════════════════════════════════
#  ENUMS
# ════════════════════════════════════════
class ContactStatus(str, enum.Enum):
    SUBSCRIBED = "subscribed"
    UNSUBSCRIBED = "unsubscribed"


class ContactAttributeType(str, enum.Enum):
    TEXT = "text"
    NUMBER = "number"
    DATE = "date"
    BOOLEAN = "boolean"
    CATEGORY = "category"


class SegmentCategory(str, enum.Enum):
    EMAIL_MARKETING = "email_marketing"
    SMS_MARKETING = "sms_marketing"
    DEMOGRAPHICS = "demographics"
    SALES = "sales"


class CampaignSendStatus(str, enum.Enum):
    SENT = "sent"
    FAILED = "failed"


class CampaignStatus(str, enum.Enum):
    DRAFT = "draft"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"


class AutomationStatus(str, enum.Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class AutomationTriggerType(str, enum.Enum):
    CONTACT_ADDED_TO_LIST = "contact_added_to_list"
    CONTACT_CREATED = "contact_created"
    MANUAL = "manual"


class AutomationLogStatus(str, enum.Enum):
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"


class TransactionalStatus(str, enum.Enum):
    DELIVERED = "delivered"
    FAILED = "failed"
    BOUNCED = "bounced"


class MessageDirection(str, enum.Enum):
    OUTBOUND = "outbound"
    INBOUND = "inbound"


# ════════════════════════════════════════
#  CONTACTS — folders, attributes, lists
# ════════════════════════════════════════
class ContactFolder(Base):
    __tablename__ = "contact_folders"
    id         = Column(String, primary_key=True, default=generate_uuid)
    name       = Column(String, nullable=False)
    created_by = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    lists = relationship("ContactList", back_populates="folder", cascade="all, delete-orphan")


class ContactAttribute(Base):
    __tablename__ = "contact_attributes"
    id         = Column(String, primary_key=True, default=generate_uuid)
    name       = Column(String, nullable=False, unique=True)
    type       = Column(pg_enum(ContactAttributeType, "brevo_contact_attribute_type"), default=ContactAttributeType.TEXT)
    created_by = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ContactList(Base):
    __tablename__ = "contact_lists"
    id          = Column(String, primary_key=True, default=generate_uuid)
    name        = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    folder_id   = Column(String, ForeignKey("contact_folders.id"), nullable=True)
    inquiry_types = Column(JSON, default=list)
    created_at  = Column(DateTime(timezone=True), server_default=func.now())

    folder  = relationship("ContactFolder", back_populates="lists")
    members = relationship("ListMembership", back_populates="contact_list", cascade="all, delete-orphan")


class Contact(Base):
    __tablename__ = "contacts"
    id            = Column(String, primary_key=True, default=generate_uuid)
    email         = Column(String, nullable=False, unique=True, index=True)
    first_name    = Column(String, nullable=True)
    last_name     = Column(String, nullable=True)
    phone         = Column(String, nullable=True)
    status        = Column(pg_enum(ContactStatus, "brevo_contact_status"), default=ContactStatus.SUBSCRIBED, index=True)
    attributes    = Column(JSON, default=dict)  # custom values keyed by ContactAttribute.name
    folder_id     = Column(String, ForeignKey("contact_folders.id"), nullable=True)
    unsubscribed_at = Column(DateTime(timezone=True), nullable=True)
    # Set when a contact unsubscribes directly off a specific campaign send —
    # backs the "Unsubscribed after a specific email campaign" segment.
    unsubscribed_via_campaign_id = Column(String, nullable=True)
    created_at    = Column(DateTime(timezone=True), server_default=func.now())
    updated_at    = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    folder = relationship("ContactFolder")
    list_memberships = relationship("ListMembership", back_populates="contact", cascade="all, delete-orphan")


class ContactExternalData(Base):
    """Admin-entered data that doesn't come from the public inquiry/newsletter
    forms — e.g. passport/travel-document details. One row per contact; saving
    it also merges these fields into Contact.attributes so they show up
    wherever attributes already render (contact detail view, segments)."""
    __tablename__ = "contact_external_data"
    id               = Column(String, primary_key=True, default=generate_uuid)
    contact_id       = Column(String, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    passport_number  = Column(String, nullable=True)
    passport_expiry  = Column(String, nullable=True)
    nationality      = Column(String, nullable=True)
    document_type    = Column(String, nullable=True)
    notes            = Column(Text, nullable=True)
    added_by         = Column(String, nullable=True)
    created_at       = Column(DateTime(timezone=True), server_default=func.now())
    updated_at       = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    contact = relationship("Contact")


class ListMembership(Base):
    __tablename__ = "contact_list_memberships"
    id         = Column(String, primary_key=True, default=generate_uuid)
    contact_id = Column(String, ForeignKey("contacts.id"), nullable=False)
    list_id    = Column(String, ForeignKey("contact_lists.id"), nullable=False)
    added_at   = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("contact_id", "list_id", name="uq_contact_list"),)

    contact = relationship("Contact", back_populates="list_memberships")
    contact_list = relationship("ContactList", back_populates="members")


# ════════════════════════════════════════
#  SEGMENTS
# ════════════════════════════════════════
class Segment(Base):
    __tablename__ = "segments"
    id         = Column(String, primary_key=True, default=generate_uuid)
    name       = Column(String, nullable=False)
    category   = Column(pg_enum(SegmentCategory, "brevo_segment_category"), nullable=False)
    # {"match": "all"|"any", "conditions": [{"field": "...", "operator": "...", "value": ...}, ...]}
    criteria   = Column(JSON, default=dict)
    created_by = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# ════════════════════════════════════════
#  CAMPAIGN ENGAGEMENT LOG (per-recipient send/open/click record)
# ════════════════════════════════════════
class CampaignSend(Base):
    __tablename__ = "campaign_sends"
    id          = Column(String, primary_key=True, default=generate_uuid)
    campaign_id = Column(String, ForeignKey("campaigns.id"), nullable=False, index=True)
    # A contact's send history is theirs — deleting the contact clears it too.
    contact_id  = Column(String, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    status      = Column(pg_enum(CampaignSendStatus, "brevo_campaign_send_status"), default=CampaignSendStatus.SENT)
    sent_at     = Column(DateTime(timezone=True), server_default=func.now())
    opened_at   = Column(DateTime(timezone=True), nullable=True)
    clicked_at  = Column(DateTime(timezone=True), nullable=True)

    contact  = relationship("Contact")
    campaign = relationship("Campaign", back_populates="sends")


# ════════════════════════════════════════
#  CONVERSATIONS — inquiry reply thread per contact
# ════════════════════════════════════════
class ContactMessage(Base):
    __tablename__ = "contact_messages"
    id          = Column(String, primary_key=True, default=generate_uuid)
    # A contact's message history is theirs — deleting the contact clears it too.
    contact_id  = Column(String, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    # Soft reference to the originating inquiry, e.g. "tours:<uuid>" / "trip:<uuid>" —
    # those tables live in other services' schemas so this can't be a real FK.
    inquiry_ref = Column(String, nullable=True, index=True)
    direction   = Column(pg_enum(MessageDirection, "brevo_message_direction"), nullable=False)
    subject     = Column(String, nullable=True)
    body        = Column(Text, nullable=False)
    created_by  = Column(String, nullable=True)  # admin user id for outbound messages
    created_at  = Column(DateTime(timezone=True), server_default=func.now(), index=True)

    contact = relationship("Contact")


# ════════════════════════════════════════
#  MARKETING — templates, campaigns, forms
# ════════════════════════════════════════
class Template(Base):
    __tablename__ = "templates"
    id            = Column(String, primary_key=True, default=generate_uuid)
    name          = Column(String, nullable=False)
    description   = Column(String, nullable=True)
    subject       = Column(String, nullable=False)
    content       = Column(Text, nullable=False)
    thumbnail     = Column(String, nullable=True)
    is_predefined = Column(Boolean, default=False)
    created_by    = Column(String, nullable=True)
    created_at    = Column(DateTime(timezone=True), server_default=func.now())


class Campaign(Base):
    __tablename__ = "campaigns"
    id           = Column(String, primary_key=True, default=generate_uuid)
    name         = Column(String, nullable=False)
    subject      = Column(String, nullable=False)
    content      = Column(Text, nullable=False)
    list_id      = Column(String, ForeignKey("contact_lists.id"), nullable=True)
    segment_id   = Column(String, nullable=True)
    template_id  = Column(String, ForeignKey("templates.id"), nullable=True)
    status       = Column(pg_enum(CampaignStatus, "brevo_campaign_status"), default=CampaignStatus.DRAFT, index=True)
    scheduled_at = Column(DateTime(timezone=True), nullable=True)
    sent_at      = Column(DateTime(timezone=True), nullable=True)
    sent_count   = Column(Integer, default=0)
    open_count   = Column(Integer, default=0)
    click_count  = Column(Integer, default=0)
    sender       = Column(String, nullable=True)
    preview_text = Column(String, nullable=True)
    created_by   = Column(String, nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())

    contact_list = relationship("ContactList")
    template     = relationship("Template")
    attachments  = relationship("CampaignAttachment", back_populates="campaign", cascade="all, delete-orphan")
    sends        = relationship("CampaignSend", back_populates="campaign", cascade="all, delete-orphan")


class CampaignAttachment(Base):
    __tablename__ = "campaign_attachments"
    id          = Column(String, primary_key=True, default=generate_uuid)
    campaign_id = Column(String, ForeignKey("campaigns.id"), nullable=False)
    filename    = Column(String, nullable=False)
    url         = Column(String, nullable=False)
    uploaded_at = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign", back_populates="attachments")


class Form(Base):
    __tablename__ = "forms"
    id         = Column(String, primary_key=True, default=generate_uuid)
    name       = Column(String, nullable=False)
    list_id    = Column(String, ForeignKey("contact_lists.id"), nullable=True)
    fields     = Column(JSON, default=list)  # [{"name": "email", "type": "email", "required": true}, ...]
    created_by = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# ════════════════════════════════════════
#  AUTOMATIONS — workflows, messages, logs
# ════════════════════════════════════════
class Automation(Base):
    __tablename__ = "automations"
    id           = Column(String, primary_key=True, default=generate_uuid)
    name         = Column(String, nullable=False)
    status       = Column(pg_enum(AutomationStatus, "brevo_automation_status"), default=AutomationStatus.INACTIVE, index=True)
    trigger_type = Column(pg_enum(AutomationTriggerType, "brevo_automation_trigger_type"), default=AutomationTriggerType.MANUAL)
    # e.g. {"list_id": "<contact_lists.id>"} for CONTACT_ADDED_TO_LIST
    trigger_config = Column(JSON, default=dict)
    created_by   = Column(String, nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())

    messages = relationship(
        "AutomationMessage", back_populates="automation",
        cascade="all, delete-orphan", order_by="AutomationMessage.step_order",
    )
    logs = relationship("AutomationLog", back_populates="automation", cascade="all, delete-orphan")


class AutomationMessage(Base):
    __tablename__ = "automation_messages"
    id             = Column(String, primary_key=True, default=generate_uuid)
    automation_id  = Column(String, ForeignKey("automations.id"), nullable=False, index=True)
    step_order     = Column(Integer, default=0)
    subject        = Column(String, nullable=False)
    content        = Column(Text, nullable=False)
    delay_minutes  = Column(Integer, default=0)  # wait time before this step fires, relative to the previous one
    created_at     = Column(DateTime(timezone=True), server_default=func.now())

    automation = relationship("Automation", back_populates="messages")


class AutomationLog(Base):
    __tablename__ = "automation_logs"
    id            = Column(String, primary_key=True, default=generate_uuid)
    automation_id = Column(String, ForeignKey("automations.id"), nullable=False, index=True)
    # Keep the log row (its "detail" text already records what was sent) even
    # if the message step is later edited away — just drop the dangling link.
    message_id    = Column(String, ForeignKey("automation_messages.id", ondelete="SET NULL"), nullable=True)
    # A contact's automation history is theirs — deleting the contact clears it too.
    contact_id    = Column(String, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    status        = Column(pg_enum(AutomationLogStatus, "brevo_automation_log_status"), default=AutomationLogStatus.SENT)
    detail        = Column(String, nullable=True)
    executed_at   = Column(DateTime(timezone=True), server_default=func.now())

    automation = relationship("Automation", back_populates="logs")
    message    = relationship("AutomationMessage")
    contact    = relationship("Contact")

    @property
    def contact_email(self) -> Optional[str]:
        return self.contact.email if self.contact else None


# ════════════════════════════════════════
#  TRANSACTIONAL — email + SMS
# ════════════════════════════════════════
class TransactionalTemplate(Base):
    __tablename__ = "transactional_templates"
    id         = Column(String, primary_key=True, default=generate_uuid)
    name       = Column(String, nullable=False)
    subject    = Column(String, nullable=False)
    content    = Column(Text, nullable=False)
    created_by = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class TransactionalEmailLog(Base):
    __tablename__ = "transactional_email_logs"
    id          = Column(String, primary_key=True, default=generate_uuid)
    to_email    = Column(String, nullable=False, index=True)
    subject     = Column(String, nullable=False)
    template_id = Column(String, ForeignKey("transactional_templates.id"), nullable=True)
    status      = Column(pg_enum(TransactionalStatus, "brevo_transactional_email_status"), default=TransactionalStatus.DELIVERED, index=True)
    sent_at     = Column(DateTime(timezone=True), server_default=func.now())
    opened_at   = Column(DateTime(timezone=True), nullable=True)
    clicked_at  = Column(DateTime(timezone=True), nullable=True)

    template = relationship("TransactionalTemplate")


class TransactionalSMSLog(Base):
    __tablename__ = "transactional_sms_logs"
    id       = Column(String, primary_key=True, default=generate_uuid)
    to_phone = Column(String, nullable=False, index=True)
    message  = Column(Text, nullable=False)
    status   = Column(pg_enum(TransactionalStatus, "brevo_transactional_sms_status"), default=TransactionalStatus.DELIVERED, index=True)
    sent_at  = Column(DateTime(timezone=True), server_default=func.now())

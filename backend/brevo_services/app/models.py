from typing import Optional
from sqlalchemy import (
    Column, String, Text, Boolean, DateTime, ForeignKey, JSON, Enum,
    UniqueConstraint, Integer, Index,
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
    # Several values from `options` (stored as a JSON list), e.g. interests.
    MULTI = "multi"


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
    SCHEDULED = "scheduled"
    SENDING = "sending"
    SENT = "sent"
    PAUSED = "paused"
    FAILED = "failed"
    CANCELLED = "cancelled"
    # cf261126 marketing: some recipients were sent, some failed.
    PARTIAL = "partial"


class AutomationStatus(str, enum.Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"
    INACTIVE = "inactive"


class AutomationTriggerType(str, enum.Enum):
    CONTACT_CREATED = "contact_created"
    CONTACT_UPDATED = "contact_updated"
    CONTACT_ADDED_TO_LIST = "contact_added_to_list"
    CONTACT_REMOVED_FROM_LIST = "contact_removed_from_list"
    FORM_SUBMITTED = "form_submitted"
    INQUIRY_CREATED = "inquiry_created"
    NEWSLETTER_SUBSCRIBED = "newsletter_subscribed"
    PASSPORT_REGISTERED = "passport_registered"
    BOOKING_CREATED = "booking_created"
    BOOKING_COMPLETED = "booking_completed"
    EMAIL_OPENED = "email_opened"
    LINK_CLICKED = "link_clicked"
    MANUAL = "manual"

    # Legacy / alias support
    CAMPAIGN_OPENED = "campaign_opened"
    CAMPAIGN_CLICKED = "campaign_clicked"
    CONTACT_STATUS_CHANGED = "contact_status_changed"


class AutomationLogStatus(str, enum.Enum):
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"


class AutomationStepType(str, enum.Enum):
    """What an automation_messages row (an automation "step") actually does."""
    SEND_EMAIL = "send_email"
    WAIT = "wait"
    WAIT_UNTIL_EVENT = "wait_until_event"
    CONDITION = "condition"
    PERCENTAGE_SPLIT = "percentage_split"
    ADD_TO_LIST = "add_to_list"
    REMOVE_FROM_LIST = "remove_from_list"
    UPDATE_CONTACT = "update_contact"
    ADD_TAG = "add_tag"
    REMOVE_TAG = "remove_tag"
    CREATE_CRM_TASK = "create_crm_task"
    CREATE_DEAL = "create_deal"
    UPDATE_DEAL = "update_deal"
    CHANGE_STATUS = "change_status"
    START_AUTOMATION = "start_automation"
    END_AUTOMATION = "end_automation"


class AutomationRunState(str, enum.Enum):
    """Durable per-contact execution state for a single automation run."""
    DRAFT = "draft"
    PENDING = "pending"
    RUNNING = "running"
    WAITING = "waiting"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class CampaignRecipientState(str, enum.Enum):
    QUEUED = "queued"
    SENDING = "sending"
    SENT = "sent"
    DELIVERED = "delivered"
    BOUNCED = "bounced"
    OPENED = "opened"
    CLICKED = "clicked"
    UNSUBSCRIBED = "unsubscribed"
    FAILED = "failed"


class ListMembershipAction(str, enum.Enum):
    ADDED = "added"
    REMOVED = "removed"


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
    """The contact field dictionary (client feedback 26/11). `name` is the
    field key (snake_case, unique). A value is stored in the real
    brevo.contacts column named by `maps_to_column` when set, otherwise in
    contacts.attributes[name] — see contact_fields.py."""
    __tablename__ = "contact_attributes"
    id         = Column(String, primary_key=True, default=generate_uuid)
    name       = Column(String, nullable=False, unique=True)
    type       = Column(pg_enum(ContactAttributeType, "brevo_contact_attribute_type"), default=ContactAttributeType.TEXT)
    label          = Column(String, nullable=True)
    field_group    = Column(String, nullable=True)       # identity | preferences | business | consent | custom
    options        = Column(JSON, default=list)          # choices for category / multi
    is_system      = Column(Boolean, default=False, nullable=False)  # standard field: cannot be deleted
    sort_order     = Column(Integer, default=0)
    maps_to_column = Column(String, nullable=True)       # real brevo.contacts column, e.g. "first_name"
    created_by = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ContactList(Base):
    __tablename__ = "contact_lists"
    id          = Column(String, primary_key=True, default=generate_uuid)
    name        = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    folder_id   = Column(String, ForeignKey("contact_folders.id"), nullable=True)
    inquiry_types = Column(JSON, default=list)
    # Soft-archive instead of delete when a list is retired but still referenced
    # by past campaigns (hard delete is already blocked by FK integrity there).
    archived_at = Column(DateTime(timezone=True), nullable=True)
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

    # ---- identity link (Contact/CRM Relationship, plan §7) ----
    # Soft link to we_travel.contacts.id — the CRM/lifecycle (LEAD/CUSTOMER)
    # source of truth. No cross-schema FK constraint; populated by
    # identity.resolve_or_create_contact(), never by raw email matching once set.
    we_travel_contact_id = Column(String, nullable=True, index=True)

    # ---- attributes promoted to real columns (were JSON-only) ----
    country  = Column(String, nullable=True)
    language = Column(String, nullable=True)
    tags     = Column(JSON, default=list)

    # ---- consent (plan §2 / Phase 8) — separate from `status` (subscription
    # state) so an inquiry can create/update a Contact without implying
    # marketing consent was ever actually given. ----
    marketing_opt_in  = Column(Boolean, default=False, nullable=False)
    consent_at        = Column(DateTime(timezone=True), nullable=True)
    consent_source    = Column(String, nullable=True)
    unsubscribe_source = Column(String, nullable=True)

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


class ListMembershipEvent(Base):
    """Add/remove history for list membership (Phase 4) — ListMembership itself
    only reflects current state; this is the audit trail."""
    __tablename__ = "contact_list_membership_events"
    id         = Column(String, primary_key=True, default=generate_uuid)
    contact_id = Column(String, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    list_id    = Column(String, ForeignKey("contact_lists.id", ondelete="CASCADE"), nullable=False, index=True)
    action     = Column(pg_enum(ListMembershipAction, "brevo_list_membership_action"), nullable=False)
    actor_id   = Column(String, nullable=True)  # admin user id, null if system/automation-driven
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ContactActivity(Base):
    """The marketing half of the unified contact timeline (Phase 21). CRM-side
    events (notes/tasks/opportunity changes) already live in
    we_travel.activity_logs — this table is only for marketing events that
    have no home today: list changes, consent changes, campaign engagement,
    automation steps, form submissions."""
    __tablename__ = "contact_activity"
    id         = Column(String, primary_key=True, default=generate_uuid)
    contact_id = Column(String, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type = Column(String, nullable=False, index=True)
    detail     = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)

    contact = relationship("Contact")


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


class CampaignRecipient(Base):
    """Replaces CampaignSend as the per-recipient send/engagement record
    (plan §5). As of Step 8, all campaign sends write here; CampaignSend
    keeps its historical pre-Step-8 rows (never deleted — see
    scripts/migrate_campaign_sends.py for the one-time, explicitly-run copy)
    but nothing writes new rows to it anymore."""
    __tablename__ = "campaign_recipients"
    id          = Column(String, primary_key=True, default=generate_uuid)
    campaign_id = Column(String, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True)
    contact_id  = Column(String, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    state       = Column(pg_enum(CampaignRecipientState, "brevo_campaign_recipient_state"), default=CampaignRecipientState.QUEUED, index=True)
    queued_at   = Column(DateTime(timezone=True), server_default=func.now())
    sent_at     = Column(DateTime(timezone=True), nullable=True)
    opened_at   = Column(DateTime(timezone=True), nullable=True)
    clicked_at  = Column(DateTime(timezone=True), nullable=True)
    unsubscribed_at = Column(DateTime(timezone=True), nullable=True)
    error_message   = Column(String, nullable=True)
    attempts    = Column(Integer, default=0)

    __table_args__ = (
        # Backs "how is this campaign's send progressing" (Step 16's recipient
        # queue panel groups by state) and analytics rollups (Step 23-adjacent).
        Index("ix_brevo_campaign_recipients_campaign_state", "campaign_id", "state"),
    )

    contact  = relationship("Contact")
    campaign = relationship("Campaign", back_populates="recipients")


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
    archived_at   = Column(DateTime(timezone=True), nullable=True)
    created_by    = Column(String, nullable=True)
    created_at    = Column(DateTime(timezone=True), server_default=func.now())
    # cf261126 marketing: the template editor's sender / reply-to / preview
    # fields (used as campaign defaults; they used to be silently dropped).
    sender_name    = Column(String, nullable=True)
    sender_email   = Column(String, nullable=True)
    reply_to_email = Column(String, nullable=True)
    preview_text   = Column(String, nullable=True)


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
    sender       = Column(String, nullable=True)  # legacy free-text sender, kept for backward compatibility
    sender_name  = Column(String, nullable=True)
    sender_email = Column(String, nullable=True)
    reply_to_email = Column(String, nullable=True)
    preview_text = Column(String, nullable=True)
    created_by   = Column(String, nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())
    # cf261126 marketing: honest send status.
    failed_count     = Column(Integer, default=0)
    total_recipients = Column(Integer, nullable=True)  # audience size at the last send attempt
    last_error       = Column(Text, nullable=True)
    send_started_at  = Column(DateTime(timezone=True), nullable=True)
    last_progress_at = Column(DateTime(timezone=True), nullable=True)  # stuck detection

    contact_list = relationship("ContactList")
    template     = relationship("Template")
    attachments  = relationship("CampaignAttachment", back_populates="campaign", cascade="all, delete-orphan")
    sends        = relationship("CampaignSend", back_populates="campaign", cascade="all, delete-orphan")
    recipients   = relationship("CampaignRecipient", back_populates="campaign", cascade="all, delete-orphan")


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
    trigger_automation_id = Column(String, ForeignKey("automations.id"), nullable=True)
    success_message = Column(Text, nullable=True)
    embed_config     = Column(JSON, nullable=True)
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
    """A single step in an automation. Historically every step was implicitly
    "send this email" — step_type now makes that explicit (defaulting to
    SEND_EMAIL so every existing row keeps behaving exactly as before) and
    config carries step-specific payload for the newer step types. next_step_id
    / branch_true_step_id / branch_false_step_id are all nullable: when unset,
    execution falls back to the existing linear step_order ordering."""
    __tablename__ = "automation_messages"
    id             = Column(String, primary_key=True, default=generate_uuid)
    automation_id  = Column(String, ForeignKey("automations.id"), nullable=False, index=True)
    step_order     = Column(Integer, default=0)
    step_type      = Column(pg_enum(AutomationStepType, "brevo_automation_step_type"), default=AutomationStepType.SEND_EMAIL, nullable=False)
    subject        = Column(String, nullable=True)
    content        = Column(Text, nullable=True)
    delay_minutes  = Column(Integer, default=0)  # wait time before this step fires, relative to the previous one
    config         = Column(JSON, default=dict)  # step-specific payload (wait minutes, condition tree, list_id, ...)
    next_step_id         = Column(String, ForeignKey("automation_messages.id"), nullable=True)
    branch_true_step_id  = Column(String, ForeignKey("automation_messages.id"), nullable=True)
    branch_false_step_id = Column(String, ForeignKey("automation_messages.id"), nullable=True)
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
    # Nullable so historical rows (predating AutomationRun) aren't broken.
    run_id        = Column(String, ForeignKey("automation_runs.id", ondelete="SET NULL"), nullable=True, index=True)
    status        = Column(pg_enum(AutomationLogStatus, "brevo_automation_log_status"), default=AutomationLogStatus.SENT)
    detail        = Column(String, nullable=True)
    executed_at   = Column(DateTime(timezone=True), server_default=func.now())

    automation = relationship("Automation", back_populates="logs")
    message    = relationship("AutomationMessage")
    contact    = relationship("Contact")
    run        = relationship("AutomationRun", back_populates="logs")

    @property
    def contact_email(self) -> Optional[str]:
        return self.contact.email if self.contact else None


class AutomationRun(Base):
    """Durable per-contact execution state for a single automation run
    (Phase 18) — the source of truth for where a contact is in a workflow.
    Must survive process/worker restarts, so every field needed to resume is
    persisted here rather than kept in memory."""
    __tablename__ = "automation_runs"
    id              = Column(String, primary_key=True, default=generate_uuid)
    automation_id   = Column(String, ForeignKey("automations.id", ondelete="CASCADE"), nullable=False, index=True)
    contact_id      = Column(String, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    current_step_id = Column(String, ForeignKey("automation_messages.id"), nullable=True)
    state           = Column(pg_enum(AutomationRunState, "brevo_automation_run_state"), default=AutomationRunState.PENDING, index=True)
    trigger_event   = Column(String, nullable=True)
    started_at      = Column(DateTime(timezone=True), server_default=func.now())
    next_run_at     = Column(DateTime(timezone=True), nullable=True, index=True)
    completed_at    = Column(DateTime(timezone=True), nullable=True)
    failed_at       = Column(DateTime(timezone=True), nullable=True)
    error           = Column(Text, nullable=True)
    retry_count     = Column(Integer, default=0)

    __table_args__ = (
        # Backs the Celery Beat sweep: WHERE state='waiting' AND next_run_at <= now()
        Index("ix_brevo_automation_runs_state_next_run_at", "state", "next_run_at"),
    )

    automation = relationship("Automation")
    contact    = relationship("Contact")
    logs       = relationship("AutomationLog", back_populates="run")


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

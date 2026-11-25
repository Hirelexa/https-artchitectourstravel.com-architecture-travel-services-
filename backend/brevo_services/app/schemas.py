from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from typing import Optional, Dict, Any, List
from datetime import datetime

from .models import (
    ContactStatus, ContactAttributeType, SegmentCategory, CampaignStatus,
    AutomationStatus, AutomationTriggerType, AutomationLogStatus, AutomationStepType,
    AutomationRunState, TransactionalStatus,
)


def _validate_segment_criteria(criteria: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Validates every condition in the criteria tree — including nested
    `groups` — against segments_engine's field/operator allowlist. Delegates
    to segments_engine (rather than duplicating the field list here) so the
    write-time validator and the query builder can never drift apart."""
    if not criteria:
        return criteria
    from .segments_engine import validate_field_operator

    def _walk(node: Any) -> None:
        if not isinstance(node, dict):
            raise ValueError("Segment criteria and each group must be an object")
        for condition in node.get("conditions") or []:
            validate_field_operator(condition.get("field"), condition.get("operator"))
        for group in node.get("groups") or []:
            _walk(group)

    _walk(criteria)
    return criteria


# ════════════════════════════════════════
#  FOLDERS
# ════════════════════════════════════════
class ContactFolderCreate(BaseModel):
    name: str


class ContactFolderResponse(BaseModel):
    id: str
    name: str
    created_by: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  ATTRIBUTES
# ════════════════════════════════════════
# Contact field dictionary (client feedback 26/11). `name` is the field key;
# `key` is accepted/returned as an alias of it.
CONTACT_FIELD_KEY_PATTERN = r"^[a-z][a-z0-9_]{0,62}$"
# Real brevo.contacts columns a field may be stored in (maps_to_column).
CONTACT_FIELD_COLUMNS = (
    "first_name", "last_name", "email", "phone", "country", "language", "marketing_opt_in",
)


def _check_maps_to_column(value: Optional[str]) -> Optional[str]:
    if value in (None, ""):
        return None
    if value not in CONTACT_FIELD_COLUMNS:
        raise ValueError(f"maps_to_column must be one of: {', '.join(CONTACT_FIELD_COLUMNS)}")
    return value


class ContactAttributeCreate(BaseModel):
    name: str
    type: ContactAttributeType = ContactAttributeType.TEXT
    label: Optional[str] = None
    field_group: Optional[str] = "custom"
    options: Optional[List[str]] = None
    sort_order: Optional[int] = None
    maps_to_column: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _key_alias(cls, values: Any) -> Any:
        if isinstance(values, dict) and not values.get("name") and values.get("key"):
            values = {**values, "name": values["key"]}
        return values

    @field_validator("name")
    @classmethod
    def _snake_case_key(cls, v: str) -> str:
        import re
        v = (v or "").strip()
        if not re.match(CONTACT_FIELD_KEY_PATTERN, v):
            raise ValueError("Field key must be snake_case: lowercase letters, digits and _ (starting with a letter)")
        return v

    @field_validator("maps_to_column")
    @classmethod
    def _valid_column(cls, v: Optional[str]) -> Optional[str]:
        return _check_maps_to_column(v)


class ContactAttributeUpdate(BaseModel):
    """Partial update. The key (`name`) never changes — existing contact values
    are stored under it. System fields keep their type and maps_to_column."""
    label: Optional[str] = None
    type: Optional[ContactAttributeType] = None
    field_group: Optional[str] = None
    options: Optional[List[str]] = None
    sort_order: Optional[int] = None
    maps_to_column: Optional[str] = None

    @field_validator("maps_to_column")
    @classmethod
    def _valid_column(cls, v: Optional[str]) -> Optional[str]:
        return _check_maps_to_column(v)


class ContactAttributeResponse(BaseModel):
    id: str
    name: str
    key: Optional[str] = None
    type: ContactAttributeType
    label: Optional[str] = None
    field_group: Optional[str] = None
    options: List[str] = []
    is_system: bool = False
    sort_order: int = 0
    maps_to_column: Optional[str] = None
    created_at: datetime

    @model_validator(mode="after")
    def _fill_key(self):
        if not self.key:
            self.key = self.name
        if not self.label:
            self.label = self.name.replace("_", " ").capitalize()
        return self

    @field_validator("options", mode="before")
    @classmethod
    def _options_list(cls, v: Any) -> List[str]:
        return [str(o) for o in v] if isinstance(v, list) else []

    @field_validator("sort_order", mode="before")
    @classmethod
    def _sort_default(cls, v: Any) -> int:
        return v if isinstance(v, int) else 0

    @field_validator("is_system", mode="before")
    @classmethod
    def _system_default(cls, v: Any) -> bool:
        return bool(v)

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  LISTS
# ════════════════════════════════════════
class ContactListCreate(BaseModel):
    name: str
    description: Optional[str] = None
    folder_id: Optional[str] = None
    inquiry_types: Optional[List[str]] = None


class ContactListUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    folder_id: Optional[str] = None
    inquiry_types: Optional[List[str]] = None


class ContactListResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    folder_id: Optional[str] = None
    inquiry_types: Optional[List[str]] = None
    archived_at: Optional[datetime] = None
    created_at: datetime
    contact_count: int = 0

    class Config:
        from_attributes = True


class ListMembershipEventResponse(BaseModel):
    id: str
    contact_id: str
    list_id: str
    action: str
    actor_id: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  CONTACTS
# ════════════════════════════════════════
class ContactCreate(BaseModel):
    email: EmailStr
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    country: Optional[str] = None
    language: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    # A contact added by staff has given no marketing consent yet, so it starts
    # unsubscribed (as in identity.resolve_or_create_contact): the status pill
    # then matches who campaigns reach. Consent is recorded with
    # POST /contacts/{id}/consent.
    status: ContactStatus = ContactStatus.UNSUBSCRIBED
    attributes: Dict[str, Any] = Field(default_factory=dict)
    folder_id: Optional[str] = None
    list_ids: List[str] = Field(default_factory=list)


class ContactConsentRecord(BaseModel):
    """Staff record that the person agreed to receive marketing emails:
    how and when they agreed (kept as the consent source, for audit)."""
    note: str = Field(min_length=3, max_length=300)


class ContactUpdate(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    country: Optional[str] = None
    language: Optional[str] = None
    tags: Optional[List[str]] = None
    status: Optional[ContactStatus] = None
    attributes: Optional[Dict[str, Any]] = None
    folder_id: Optional[str] = None


class ContactResponse(BaseModel):
    id: str
    email: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    country: Optional[str] = None
    language: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    status: ContactStatus
    attributes: Dict[str, Any] = Field(default_factory=dict)
    folder_id: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None
    # cf261126 contacts-ui: consent columns, read-only here, so the admin
    # contacts page can show the newsletter/consent field and its source.
    marketing_opt_in: Optional[bool] = None
    consent_at: Optional[datetime] = None
    consent_source: Optional[str] = None

    class Config:
        from_attributes = True


class PaginatedContacts(BaseModel):
    items: List[ContactResponse]
    total: int
    skip: int
    limit: int


class BulkAddMembersRequest(BaseModel):
    contact_ids: List[str]


class BulkAddMembersResponse(BaseModel):
    added: int
    skipped: int


class ContactTimelineEvent(BaseModel):
    source: str  # "marketing" | "automation" | "campaign" | "crm" | "booking"
    event_type: str
    detail: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ContactImportResult(BaseModel):
    created: int
    updated: int
    skipped: int
    errors: List[str] = []


# ════════════════════════════════════════
#  CONTACT EXTERNAL DATA (admin-entered, e.g. passport info)
# ════════════════════════════════════════
class ContactExternalDataUpsert(BaseModel):
    passport_number: Optional[str] = None
    passport_expiry: Optional[str] = None
    nationality: Optional[str] = None
    document_type: Optional[str] = None
    notes: Optional[str] = None


class ContactExternalDataResponse(BaseModel):
    id: str
    contact_id: str
    passport_number: Optional[str] = None
    passport_expiry: Optional[str] = None
    nationality: Optional[str] = None
    document_type: Optional[str] = None
    notes: Optional[str] = None
    added_by: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  CONTACT MESSAGES (inquiry reply thread)
# ════════════════════════════════════════
class ContactMessageCreate(BaseModel):
    inquiry_ref: Optional[str] = None
    subject: Optional[str] = None
    body: str
    # True when the caller already sent this email through another path (e.g.
    # the Inquiries page's existing reply flow) and just wants it recorded on
    # the contact's thread — skips a second, duplicate send.
    already_sent: bool = False


class InboundReplyRequest(BaseModel):
    from_email: EmailStr
    inquiry_ref: Optional[str] = None
    subject: Optional[str] = None
    body: str


class ContactMessageResponse(BaseModel):
    id: str
    contact_id: str
    inquiry_ref: Optional[str] = None
    direction: str
    subject: Optional[str] = None
    body: str
    created_by: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  SEGMENTS
# ════════════════════════════════════════
class SegmentCreate(BaseModel):
    name: str
    category: SegmentCategory
    criteria: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("criteria")
    @classmethod
    def _check_criteria(cls, v):
        return _validate_segment_criteria(v)


class SegmentUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[SegmentCategory] = None
    criteria: Optional[Dict[str, Any]] = None

    @field_validator("criteria")
    @classmethod
    def _check_criteria(cls, v):
        return _validate_segment_criteria(v)


class SegmentResponse(BaseModel):
    id: str
    name: str
    category: SegmentCategory
    criteria: Dict[str, Any] = Field(default_factory=dict)
    created_by: Optional[str] = None
    created_at: datetime
    contact_count: int = 0

    class Config:
        from_attributes = True


class PredefinedSegmentResponse(BaseModel):
    key: str
    name: str
    category: SegmentCategory
    description: str
    contact_count: int = 0


# ════════════════════════════════════════
#  TEMPLATES
# ════════════════════════════════════════
class TemplateCreate(BaseModel):
    name: str
    description: Optional[str] = None
    subject: str
    content: str
    thumbnail: Optional[str] = None
    # cf261126 marketing: persisted (they used to be dropped); used as the
    # defaults of campaigns that use this template.
    sender_name: Optional[str] = None
    sender_email: Optional[EmailStr] = None
    reply_to_email: Optional[EmailStr] = None
    preview_text: Optional[str] = None

    @field_validator("sender_email", "reply_to_email", mode="before")
    @classmethod
    def _blank_email_is_none(cls, v):
        return None if isinstance(v, str) and not v.strip() else v


class TemplateResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    subject: str
    content: str
    thumbnail: Optional[str] = None
    sender_name: Optional[str] = None
    sender_email: Optional[str] = None
    reply_to_email: Optional[str] = None
    preview_text: Optional[str] = None
    is_predefined: bool
    archived_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True


class TemplatePreviewResponse(BaseModel):
    subject: str
    content: str


class TemplateTestSendRequest(BaseModel):
    to_email: EmailStr
    variables: Dict[str, Any] = Field(default_factory=dict)


# ════════════════════════════════════════
#  CAMPAIGNS
# ════════════════════════════════════════
class CampaignAttachmentResponse(BaseModel):
    id: str
    filename: str
    url: str
    uploaded_at: datetime

    class Config:
        from_attributes = True


def _blank_to_none(v):
    return None if isinstance(v, str) and not v.strip() else v


class CampaignCreate(BaseModel):
    name: str
    list_id: Optional[str] = None
    segment_id: Optional[str] = None
    subject: Optional[str] = None
    content: Optional[str] = None
    template_id: Optional[str] = None
    scheduled_at: Optional[datetime] = None
    sender: Optional[str] = None
    sender_name: Optional[str] = None
    sender_email: Optional[EmailStr] = None
    reply_to_email: Optional[EmailStr] = None
    preview_text: Optional[str] = None

    @field_validator("sender_email", "reply_to_email", "template_id", "list_id", "segment_id", mode="before")
    @classmethod
    def _blank_is_none(cls, v):
        return _blank_to_none(v)


class CampaignUpdate(BaseModel):
    name: Optional[str] = None
    subject: Optional[str] = None
    content: Optional[str] = None
    list_id: Optional[str] = None
    segment_id: Optional[str] = None
    template_id: Optional[str] = None
    scheduled_at: Optional[datetime] = None
    sender: Optional[str] = None
    sender_name: Optional[str] = None
    sender_email: Optional[EmailStr] = None
    reply_to_email: Optional[EmailStr] = None
    preview_text: Optional[str] = None

    @field_validator("sender_email", "reply_to_email", "template_id", "list_id", "segment_id", mode="before")
    @classmethod
    def _blank_is_none(cls, v):
        return _blank_to_none(v)


class CampaignResponse(BaseModel):
    id: str
    name: str
    subject: str
    content: str
    list_id: Optional[str] = None
    segment_id: Optional[str] = None
    template_id: Optional[str] = None
    status: CampaignStatus
    scheduled_at: Optional[datetime] = None
    sent_at: Optional[datetime] = None
    sent_count: int = 0
    open_count: int = 0
    click_count: int = 0
    sender: Optional[str] = None
    sender_name: Optional[str] = None
    sender_email: Optional[str] = None
    reply_to_email: Optional[str] = None
    preview_text: Optional[str] = None
    created_at: datetime
    attachments: List[CampaignAttachmentResponse] = Field(default_factory=list)
    # Recipients the email was actually sent to (failures are NOT included).
    recipient_count: int = 0
    # cf261126 marketing: honest status.
    failed_count: Optional[int] = 0
    total_recipients: Optional[int] = None
    last_error: Optional[str] = None
    send_started_at: Optional[datetime] = None
    last_progress_at: Optional[datetime] = None
    is_stuck: bool = False

    class Config:
        from_attributes = True


class CampaignScheduleRequest(BaseModel):
    scheduled_at: datetime


class CampaignRecipientResponse(BaseModel):
    id: str
    campaign_id: str
    contact_id: str
    state: str
    queued_at: datetime
    sent_at: Optional[datetime] = None
    opened_at: Optional[datetime] = None
    clicked_at: Optional[datetime] = None
    unsubscribed_at: Optional[datetime] = None
    error_message: Optional[str] = None

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  FORMS
# ════════════════════════════════════════
class FormFieldSpec(BaseModel):
    name: str
    type: str = "text"
    required: bool = False


class FormCreate(BaseModel):
    name: str
    list_id: Optional[str] = None
    fields: List[FormFieldSpec] = Field(default_factory=list)


class FormResponse(BaseModel):
    id: str
    name: str
    list_id: Optional[str] = None
    fields: List[Dict[str, Any]] = Field(default_factory=list)
    created_at: datetime

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  AUTOMATIONS
# ════════════════════════════════════════
class AutomationMessageCreate(BaseModel):
    step_type: AutomationStepType = AutomationStepType.SEND_EMAIL
    subject: Optional[str] = None
    content: Optional[str] = None
    step_order: int = 0
    delay_minutes: int = 0
    config: Dict[str, Any] = Field(default_factory=dict)
    next_step_id: Optional[str] = None
    branch_true_step_id: Optional[str] = None
    branch_false_step_id: Optional[str] = None

    @field_validator("config")
    @classmethod
    def _check_condition_config(cls, v, info):
        # A CONDITION step's config.condition (if present) must reference a
        # valid segment field/operator — reuse the same validator segments do,
        # so an automation branch can't be saved with a condition that could
        # never actually match anything.
        step_type = info.data.get("step_type")
        if step_type == AutomationStepType.CONDITION and v and v.get("condition"):
            from .segments_engine import validate_field_operator
            cond = v["condition"]
            validate_field_operator(cond.get("field"), cond.get("operator"))
        return v


class AutomationMessageUpdate(BaseModel):
    step_type: Optional[AutomationStepType] = None
    subject: Optional[str] = None
    content: Optional[str] = None
    step_order: Optional[int] = None
    delay_minutes: Optional[int] = None
    config: Optional[Dict[str, Any]] = None
    next_step_id: Optional[str] = None
    branch_true_step_id: Optional[str] = None
    branch_false_step_id: Optional[str] = None


class AutomationMessageResponse(BaseModel):
    id: str
    automation_id: str
    step_type: AutomationStepType
    subject: Optional[str] = None
    content: Optional[str] = None
    step_order: int
    delay_minutes: int
    config: Dict[str, Any] = Field(default_factory=dict)
    next_step_id: Optional[str] = None
    branch_true_step_id: Optional[str] = None
    branch_false_step_id: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class AutomationCreate(BaseModel):
    name: str
    trigger_type: AutomationTriggerType = AutomationTriggerType.MANUAL
    trigger_config: Dict[str, Any] = Field(default_factory=dict)


class AutomationUpdate(BaseModel):
    name: Optional[str] = None
    status: Optional[AutomationStatus] = None
    trigger_type: Optional[AutomationTriggerType] = None
    trigger_config: Optional[Dict[str, Any]] = None


class AutomationResponse(BaseModel):
    id: str
    name: str
    status: AutomationStatus
    trigger_type: AutomationTriggerType
    trigger_config: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    messages: List[AutomationMessageResponse] = Field(default_factory=list)

    class Config:
        from_attributes = True


class AutomationLogResponse(BaseModel):
    id: str
    automation_id: str
    message_id: Optional[str] = None
    contact_id: str
    contact_email: Optional[str] = None
    run_id: Optional[str] = None
    status: AutomationLogStatus
    detail: Optional[str] = None
    executed_at: datetime

    class Config:
        from_attributes = True


class AutomationRunResponse(BaseModel):
    id: str
    automation_id: str
    contact_id: str
    current_step_id: Optional[str] = None
    state: AutomationRunState
    trigger_event: Optional[str] = None
    started_at: datetime
    next_run_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    failed_at: Optional[datetime] = None
    error: Optional[str] = None
    retry_count: int = 0

    class Config:
        from_attributes = True


# ════════════════════════════════════════
#  TRANSACTIONAL
# ════════════════════════════════════════
class TransactionalTemplateCreate(BaseModel):
    name: str
    subject: str
    content: str


class TransactionalTemplateResponse(BaseModel):
    id: str
    name: str
    subject: str
    content: str
    created_at: datetime

    class Config:
        from_attributes = True


class EmailAttachment(BaseModel):
    filename: str
    content_base64: str


class TransactionalEmailSendRequest(BaseModel):
    to_email: Optional[EmailStr] = None
    to_emails: Optional[List[EmailStr]] = None
    subject: Optional[str] = None
    content: Optional[str] = None
    template_id: Optional[str] = None
    sender_name: Optional[str] = None
    sender_email: Optional[EmailStr] = None
    reply_to_email: Optional[EmailStr] = None
    reply_to_name: Optional[str] = None
    attachments: Optional[List[EmailAttachment]] = None
    scheduled_at: Optional[str] = None


class TransactionalEmailLogResponse(BaseModel):
    id: str
    to_email: str
    subject: str
    template_id: Optional[str] = None
    status: TransactionalStatus
    sent_at: datetime
    opened_at: Optional[datetime] = None
    clicked_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class TransactionalSMSSendRequest(BaseModel):
    to_phone: str
    message: str


class TransactionalSMSLogResponse(BaseModel):
    id: str
    to_phone: str
    message: str
    status: TransactionalStatus
    sent_at: datetime

    class Config:
        from_attributes = True


class TransactionalStats(BaseModel):
    total_sent: int
    delivered: int
    bounced_or_failed: int
    opened: int = 0
    clicked: int = 0
    last_24h: int = 0


# ════════════════════════════════════════
#  DASHBOARD
# ════════════════════════════════════════
class DashboardResponse(BaseModel):
    contacts_total: int
    contacts_subscribed: int
    contacts_unsubscribed: int
    contacts_new_last_30_days: int
    lists_total: int
    campaigns_total: int
    campaigns_sent: int
    campaigns_draft: int
    emails_sent_last_30_days: int
    automations_total: int
    automations_active: int
    automation_runs_last_30_days: int
    transactional_emails_last_30_days: int
    transactional_sms_last_30_days: int
    email_capacity_total: int
    email_capacity_remaining: int
    recent_campaigns: List[CampaignResponse] = Field(default_factory=list)


# ════════════════════════════════════════
#  MISC
# ════════════════════════════════════════
class FileUploadResponse(BaseModel):
    filename: str
    url: str
    size: int

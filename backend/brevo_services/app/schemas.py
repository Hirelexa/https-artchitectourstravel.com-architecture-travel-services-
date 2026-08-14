from pydantic import BaseModel, EmailStr, Field, field_validator
from typing import Optional, Dict, Any, List
from datetime import datetime

from .models import (
    ContactStatus, ContactAttributeType, SegmentCategory, CampaignStatus,
    AutomationStatus, AutomationTriggerType, AutomationLogStatus, TransactionalStatus,
)


# The only four segment-condition fields the product allows:
#   BD Newsletter (consent), Idioma (language), Tipo de cliente (client type), Status.
ALLOWED_SEGMENT_FIELDS = {"status", "attribute:bd_newsletter", "attribute:idioma", "attribute:tipo_de_cliente"}


def _validate_segment_criteria(criteria: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not criteria:
        return criteria
    for condition in criteria.get("conditions") or []:
        field = condition.get("field")
        if field not in ALLOWED_SEGMENT_FIELDS:
            raise ValueError(
                f"Segment condition field '{field}' is not allowed — only "
                f"{sorted(ALLOWED_SEGMENT_FIELDS)} may be used"
            )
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
class ContactAttributeCreate(BaseModel):
    name: str
    type: ContactAttributeType = ContactAttributeType.TEXT


class ContactAttributeResponse(BaseModel):
    id: str
    name: str
    type: ContactAttributeType
    created_at: datetime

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
    created_at: datetime
    contact_count: int = 0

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
    status: ContactStatus = ContactStatus.SUBSCRIBED
    attributes: Dict[str, Any] = Field(default_factory=dict)
    folder_id: Optional[str] = None
    list_ids: List[str] = Field(default_factory=list)


class ContactUpdate(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    status: Optional[ContactStatus] = None
    attributes: Optional[Dict[str, Any]] = None
    folder_id: Optional[str] = None


class ContactResponse(BaseModel):
    id: str
    email: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    status: ContactStatus
    attributes: Dict[str, Any] = Field(default_factory=dict)
    folder_id: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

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


class TemplateResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    subject: str
    content: str
    thumbnail: Optional[str] = None
    is_predefined: bool
    created_at: datetime

    class Config:
        from_attributes = True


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


class CampaignCreate(BaseModel):
    name: str
    list_id: Optional[str] = None
    segment_id: Optional[str] = None
    subject: Optional[str] = None
    content: Optional[str] = None
    template_id: Optional[str] = None
    scheduled_at: Optional[datetime] = None
    sender: Optional[str] = None
    preview_text: Optional[str] = None


class CampaignUpdate(BaseModel):
    name: Optional[str] = None
    subject: Optional[str] = None
    content: Optional[str] = None
    list_id: Optional[str] = None
    segment_id: Optional[str] = None
    template_id: Optional[str] = None
    scheduled_at: Optional[datetime] = None
    sender: Optional[str] = None
    preview_text: Optional[str] = None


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
    preview_text: Optional[str] = None
    created_at: datetime
    attachments: List[CampaignAttachmentResponse] = Field(default_factory=list)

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
    subject: str
    content: str
    step_order: int = 0
    delay_minutes: int = 0


class AutomationMessageUpdate(BaseModel):
    subject: Optional[str] = None
    content: Optional[str] = None
    step_order: Optional[int] = None
    delay_minutes: Optional[int] = None


class AutomationMessageResponse(BaseModel):
    id: str
    automation_id: str
    subject: str
    content: str
    step_order: int
    delay_minutes: int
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
    status: AutomationLogStatus
    detail: Optional[str] = None
    executed_at: datetime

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

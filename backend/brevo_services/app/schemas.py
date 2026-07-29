from pydantic import BaseModel, EmailStr, Field
from typing import Optional, Dict, Any, List
from datetime import datetime

from .models import (
    ContactStatus, ContactAttributeType, SegmentCategory, CampaignStatus,
    AutomationStatus, AutomationTriggerType, AutomationLogStatus, TransactionalStatus,
)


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


# ════════════════════════════════════════
#  SEGMENTS
# ════════════════════════════════════════
class SegmentCreate(BaseModel):
    name: str
    category: SegmentCategory
    criteria: Dict[str, Any] = Field(default_factory=dict)


class SegmentUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[SegmentCategory] = None
    criteria: Optional[Dict[str, Any]] = None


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


class TransactionalEmailSendRequest(BaseModel):
    to_email: EmailStr
    subject: Optional[str] = None
    content: Optional[str] = None
    template_id: Optional[str] = None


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

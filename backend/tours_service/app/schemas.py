import datetime
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field

FormType = Literal["contact", "tour-package", "tailor-made", "talk", "workshop"]
# Legacy values kept valid for existing rows/back-compat; new inquiries
# default to the CRM lifecycle vocabulary (plan Step 5 / Phase 2).
InquiryStatus = Literal[
    "received", "in_review", "responded", "closed",
    "New", "In Progress", "Qualified", "Converted", "Closed", "Lost",
]
TestimonialTag = Literal["talks", "workshops", "events"]
BlogPostTag = Literal["Essay", "Journal", "Guide", "History"]


class ListMeta(BaseModel):
    total: int
    page: int | None = None
    limit: int | None = None


# ---------------------------------------------------------------------------
# Destinations
# ---------------------------------------------------------------------------


class DestinationOut(BaseModel):
    slug: str
    name: str
    country: str
    continent: str
    image: str
    description: str
    sourceUrl: str | None = None
    is_bookable: bool = True
    vat_rate: float = 0.0
    base_price_4h: float = 350.0
    base_price_8h: float = 700.0


class DestinationListResponse(BaseModel):
    data: list[DestinationOut]
    meta: ListMeta


class RegionCount(BaseModel):
    region: str
    count: int


class RegionsResponse(BaseModel):
    data: list[RegionCount]


# ---------------------------------------------------------------------------
# Tour packages
# ---------------------------------------------------------------------------


class TourPackageOut(BaseModel):
    id: int | None = None
    duration: str
    title: str
    body: str


class TourPackageCreate(BaseModel):
    duration: str
    title: str
    body: str


class TourPackageUpdate(BaseModel):
    duration: str | None = None
    title: str | None = None
    body: str | None = None


class TourPackagesResponse(BaseModel):
    data: list[TourPackageOut]


# ---------------------------------------------------------------------------
# Reviews
# ---------------------------------------------------------------------------


class ReviewOut(BaseModel):
    id: str
    context: str
    authorName: str
    body: str
    createdAt: datetime.datetime


class ReviewsResponse(BaseModel):
    data: list[ReviewOut]
    meta: ListMeta


class ReviewCreate(BaseModel):
    context: str
    authorName: str
    body: str


class ReviewUpdate(BaseModel):
    context: str | None = None
    authorName: str | None = None
    body: str | None = None


# ---------------------------------------------------------------------------
# Testimonials
# ---------------------------------------------------------------------------


class TestimonialOut(BaseModel):
    id: str
    tag: TestimonialTag
    quote: str
    authorName: str
    language: str = "ENG"


class TestimonialCreate(BaseModel):
    tag: TestimonialTag
    quote: str
    authorName: str
    language: str = "ENG"


class TestimonialUpdate(BaseModel):
    tag: TestimonialTag | None = None
    quote: str | None = None
    authorName: str | None = None
    language: str | None = None


class TestimonialsResponse(BaseModel):
    data: list[TestimonialOut]


# ---------------------------------------------------------------------------
# Blog posts
# ---------------------------------------------------------------------------


class BlogPostOut(BaseModel):
    id: str
    title: str
    image: str
    tag: BlogPostTag
    url: str
    publishedAt: datetime.datetime


class BlogPostsResponse(BaseModel):
    data: list[BlogPostOut]
    meta: ListMeta


class BlogPostCreate(BaseModel):
    title: str
    image_url: str
    tag: str = "Guide"
    url: str


class BlogPostUpdate(BaseModel):
    title: str | None = None
    image_url: str | None = None
    tag: str | None = None
    url: str | None = None


# ---------------------------------------------------------------------------
# News
# ---------------------------------------------------------------------------


class NewsArticleOut(BaseModel):
    id: str
    image: str
    title: str
    body: str
    url: str
    publishedAt: datetime.datetime


class NewsResponse(BaseModel):
    data: list[NewsArticleOut]


class NewsArticleCreate(BaseModel):
    title: str
    body: str
    image_url: str
    url: str


class NewsArticleUpdate(BaseModel):
    title: str | None = None
    body: str | None = None
    image_url: str | None = None
    url: str | None = None


# ---------------------------------------------------------------------------
# Events info
# ---------------------------------------------------------------------------


class EventCategoryOut(BaseModel):
    title: str
    body: str
    images: list[str] = []


# Event Category CRUD
class EventCategoryBase(BaseModel):
    title: str
    body: str
    sort_order: int = 0
    image_urls: str | None = None
    language: str = "ENG"


class EventCategoryCreate(EventCategoryBase):
    pass


class EventCategoryUpdate(BaseModel):
    title: str | None = None
    body: str | None = None
    sort_order: int | None = None
    image_urls: str | None = None
    language: str | None = None


class EventCategoryDetailOut(EventCategoryBase):
    id: int

    class Config:
        from_attributes = True


class EventCategoryListResponse(BaseModel):
    data: list[EventCategoryDetailOut]


class EventOfferOut(BaseModel):
    title: str
    body: str


# Event Offer CRUD
class EventOfferBase(BaseModel):
    title: str
    body: str
    sort_order: int = 0
    language: str = "ENG"


class EventOfferCreate(EventOfferBase):
    pass


class EventOfferUpdate(BaseModel):
    title: str | None = None
    body: str | None = None
    sort_order: int | None = None
    language: str | None = None


class EventOfferDetailOut(EventOfferBase):
    id: int

    class Config:
        from_attributes = True


class EventOfferListResponse(BaseModel):
    data: list[EventOfferDetailOut]


class EventProcessStepOut(BaseModel):
    step: str
    title: str
    body: str


# Event Process Step CRUD
class EventProcessStepBase(BaseModel):
    step_number: str
    title: str
    body: str
    sort_order: int = 0
    language: str = "ENG"


class EventProcessStepCreate(EventProcessStepBase):
    pass


class EventProcessStepUpdate(BaseModel):
    step_number: str | None = None
    title: str | None = None
    body: str | None = None
    sort_order: int | None = None
    language: str | None = None


class EventProcessStepDetailOut(EventProcessStepBase):
    id: int

    class Config:
        from_attributes = True


class EventProcessStepListResponse(BaseModel):
    data: list[EventProcessStepDetailOut]


class EventsInfoResponse(BaseModel):
    categories: list[EventCategoryOut]
    offer: list[EventOfferOut]
    process: list[EventProcessStepOut]


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------


class StatsResponse(BaseModel):
    collaborators: int
    cities: int
    countries: int
    personsPerYear: int
    clients: int


class StatsUpdate(BaseModel):
    collaborators: int
    cities: int
    countries: int
    personsPerYear: int
    clients: int


# ---------------------------------------------------------------------------
# Inquiries
# ---------------------------------------------------------------------------


class InquiryCreate(BaseModel):
    formType: FormType
    name: str = Field(min_length=1)
    email: EmailStr
    city: str | None = None
    date: datetime.date | None = None
    packageType: str | None = None
    groupSize: str | None = None
    duration: str | None = None
    interests: str | None = None
    message: str = Field(min_length=1)
    source: str | None = None
    language: str | None = "English"
    # cf261126 contact-data: sent by the Tours site (architectural-canvas) and
    # saved on the contact (they used to be silently dropped).
    phone: str | None = Field(default=None, max_length=60)
    country: str | None = Field(default=None, max_length=120)
    # GDPR: marketing consent only when the newsletter box was ticked.
    subscribeNewsletter: bool = False
    # Admin-added CMS form fields as {key: value}.
    fields: dict[str, Any] | None = None
    # Form fields 01/12: the form's required privacy-policy checkbox.
    privacyConsent: bool | None = None


class InquiryResponse(BaseModel):
    id: str
    status: InquiryStatus
    createdAt: datetime.datetime


class InquiryDetailOut(BaseModel):
    id: str
    formType: str
    status: InquiryStatus
    name: str
    email: EmailStr
    city: str | None = None
    date: datetime.date | None = None
    packageType: str | None = None
    groupSize: str | None = None
    duration: str | None = None
    interests: str | None = None
    message: str
    source: str | None = None
    language: str | None = None
    createdAt: datetime.datetime
    brevoContactId: str | None = None
    # Kept in tours.inquiries.extra_fields (see crud._inquiry_extra_fields).
    phone: str | None = None
    country: str | None = None
    subscribeNewsletter: bool = False
    formFields: dict[str, Any] | None = None
    privacyConsent: bool | None = None
    privacyConsentAt: datetime.datetime | None = None


class InquiriesResponse(BaseModel):
    data: list[InquiryDetailOut]


# ---------------------------------------------------------------------------
# Uploads
# ---------------------------------------------------------------------------


class ImageUploadResponse(BaseModel):
    url: str
    # Videos only: still being converted to a web-playable MP4 in the
    # background; the URL already works and switches to the converted file.
    processing: bool = False


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class ErrorResponse(BaseModel):
    error: str


class ValidationErrorResponse(BaseModel):
    error: str
    fields: dict[str, str]


# Page Gallery CRUD
class PageGalleryBase(BaseModel):
    page_slug: str
    image_urls: str | None = None


class PageGalleryCreate(PageGalleryBase):
    pass


class PageGalleryUpdate(BaseModel):
    image_urls: str | None = None


class PageGalleryOut(BaseModel):
    id: int
    page_slug: str
    image_urls: str | None = None
    images: list[str] = []

    class Config:
        from_attributes = True


class PageGalleryListResponse(BaseModel):
    data: list[PageGalleryOut]


class CmsSectionUpsert(BaseModel):
    title: str | None = None
    subtitle: str | None = None
    body: str | None = None
    image_url: str | None = None
    media_json: str | None = None
    sort_order: int | None = None


class CmsSectionItemUpsert(BaseModel):
    title: str | None = None
    subtitle: str | None = None
    body: str | None = None
    image_url: str | None = None
    link_url: str | None = None
    sort_order: int | None = None


class CmsSectionItemOut(BaseModel):
    id: int
    title: str | None = None
    subtitle: str | None = None
    body: str | None = None
    image_url: str | None = None
    link_url: str | None = None
    sort_order: int
    # City pages (audit 30/11 B3): true when this language has no text of its
    # own and title/subtitle/body are the fallback_lang (English) text. The
    # Admin shows such fields empty with the English text as placeholder.
    is_fallback: bool = False
    fallback_lang: str | None = None

    class Config:
        from_attributes = True


class CmsSectionOut(BaseModel):
    id: int
    section_key: str
    title: str | None = None
    subtitle: str | None = None
    body: str | None = None
    image_url: str | None = None
    media_json: str | None = None
    sort_order: int | None = 0
    is_fallback: bool = False  # see CmsSectionItemOut.is_fallback
    fallback_lang: str | None = None
    items: list[CmsSectionItemOut] = []

    class Config:
        from_attributes = True


class CmsPageOut(BaseModel):
    id: int
    slug: str
    title: str | None = None
    is_published: bool
    sections: list[CmsSectionOut] = []

    class Config:
        from_attributes = True


class CmsPageListResponse(BaseModel):
    data: list[CmsPageOut]


class CmsFormFieldUpsert(BaseModel):
    name: str | None = None
    label: str | None = None
    field_type: str | None = None
    required: bool | None = None
    options: list[str] | None = None
    sort_order: int | None = None


class CmsFormFieldOut(BaseModel):
    id: int
    name: str
    label: str
    field_type: str
    required: bool
    options: list[str] | None = None
    sort_order: int

    class Config:
        from_attributes = True


class CmsFormUpsert(BaseModel):
    title: str | None = None
    description: str | None = None
    button_text: str | None = None
    success_message: str | None = None


class CmsFormOut(BaseModel):
    id: int
    form_key: str
    title: str | None = None
    fields: list[CmsFormFieldOut] = []

    class Config:
        from_attributes = True


class CmsFormListResponse(BaseModel):
    data: list[CmsFormOut]

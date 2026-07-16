import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

FormType = Literal["contact", "tour-package", "tailor-made", "talk", "workshop"]
InquiryStatus = Literal["received", "in_review", "responded", "closed"]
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


class DestinationListResponse(BaseModel):
    data: list[DestinationOut]
    meta: ListMeta


class RegionCount(BaseModel):
    region: str
    count: int


class RegionsResponse(BaseModel):
    data: list[RegionCount]


# ---------------------------------------------------------------------------
# Tours
# ---------------------------------------------------------------------------


class TourMetaOut(BaseModel):
    label: str
    value: str


class TourListItem(BaseModel):
    slug: str
    title: str
    city: str
    heroImage: str
    gallery: list[str]
    meta: list[TourMetaOut]
    relatedSlugs: list[str]


class TourListResponse(BaseModel):
    data: list[TourListItem]
    meta: ListMeta


class TourDetail(TourListItem):
    description: list[str]
    sourceUrl: str | None = None


# ---------------------------------------------------------------------------
# Tour packages
# ---------------------------------------------------------------------------


class TourPackageOut(BaseModel):
    duration: str
    title: str
    body: str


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


# ---------------------------------------------------------------------------
# Testimonials
# ---------------------------------------------------------------------------


class TestimonialOut(BaseModel):
    id: str
    tag: TestimonialTag
    quote: str
    authorName: str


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


# ---------------------------------------------------------------------------
# Events info
# ---------------------------------------------------------------------------


class EventCategoryOut(BaseModel):
    title: str
    body: str


class EventOfferOut(BaseModel):
    title: str
    body: str


class EventProcessStepOut(BaseModel):
    step: str
    title: str
    body: str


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


class InquiryResponse(BaseModel):
    id: str
    status: InquiryStatus
    createdAt: datetime.datetime


# ---------------------------------------------------------------------------
# Uploads
# ---------------------------------------------------------------------------


class ImageUploadResponse(BaseModel):
    url: str


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class ErrorResponse(BaseModel):
    error: str


class ValidationErrorResponse(BaseModel):
    error: str
    fields: dict[str, str]

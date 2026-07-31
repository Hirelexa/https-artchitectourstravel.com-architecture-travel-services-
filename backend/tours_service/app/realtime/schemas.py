"""Event envelope + event type registry shared by the webhook publisher/receiver.

Adding a new event type requires nothing beyond adding its string here and
registering a handler in `handlers.py` on whichever service needs to react to it.
"""
from typing import Any, Literal
from pydantic import BaseModel

ServiceName = Literal["trip", "tours", "we_travel"]

ALL_SERVICES: set[ServiceName] = {"trip", "tours", "we_travel"}

EVENT_TYPES: set[str] = {
    "contact.created",
    "contact.updated",
    "booking.created",
    "booking.updated",
    "trip.created",
    "trip.updated",
    "trip.deleted",
    "tour.created",
    "tour.updated",
    "tour.deleted",
    "destination.created",
    "destination.updated",
    "destination.deleted",
    "payment.completed",
    "invoice.created",
    "review.created",
    "review.updated",
    "review.deleted",
    "notification.created",
    "availability.updated",
    "tour_package.created",
    "tour_package.updated",
    "tour_package.deleted",
    "testimonial.created",
    "testimonial.updated",
    "testimonial.deleted",
    "blog_post.created",
    "blog_post.updated",
    "blog_post.deleted",
    "news.created",
    "news.updated",
    "news.deleted",
    "stats.updated",
    "calendar_event.created",
    "calendar_event.deleted",
    "event_offer.created",
    "event_offer.updated",
    "event_offer.deleted",
}


class WebhookEnvelope(BaseModel):
    event_id: str
    event_type: str
    source_service: ServiceName
    occurred_at: str
    data: dict[str, Any]

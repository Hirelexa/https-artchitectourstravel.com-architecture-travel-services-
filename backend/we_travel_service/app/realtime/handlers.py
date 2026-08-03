"""Registry of inbound-webhook handlers for we_travel_service.

Each handler receives (db, data) for one already-committed remote event and must
NOT call `enqueue_and_broadcast` itself — applying a synced change never re-emits
an outbound webhook, which is what prevents infinite loops between services.
"""
from sqlalchemy.orm import Session

from .. import models


def handle_contact_created(db: Session, data: dict) -> None:
    """trip-service and tours_service already upsert the inquirer directly into
    `we_travel.contacts` (see their inquiry-creation endpoints) since they share
    this Postgres instance — so there is nothing left to persist here. This
    handler's only job is to exist so the event still flows through the inbox
    dedupe + local SSE broadcast in `receiver.py`, giving the WeTravel admin an
    instant live update in its contacts list."""
    return None


def handle_booking_created(db: Session, data: dict) -> None:
    """Same rationale as handle_contact_created: trip-service bookings already
    live in this shared database; the WeTravel admin just needs the live nudge."""
    return None


def handle_review_created(db: Session, data: dict) -> None:
    """tours_service reviews are read live from its own API, not mirrored here —
    this exists purely to drive the local SSE broadcast for the admin UI."""
    return None


def handle_review_updated(db: Session, data: dict) -> None:
    return None


def handle_review_deleted(db: Session, data: dict) -> None:
    return None


def _broadcast_only(db: Session, data: dict) -> None:
    """Shared no-op for content that tours_service/trip-service owns and this
    service reads live from their APIs rather than mirroring — the event still
    flows through inbox dedupe + the local SSE broadcast in receiver.py, which
    is all the admin UI needs for an instant live-update nudge."""
    return None


HANDLERS = {
    "contact.created": handle_contact_created,
    "booking.created": handle_booking_created,
    "review.created": handle_review_created,
    "review.updated": handle_review_updated,
    "review.deleted": handle_review_deleted,
    "tour_package.created": _broadcast_only,
    "tour_package.updated": _broadcast_only,
    "tour_package.deleted": _broadcast_only,
    "testimonial.created": _broadcast_only,
    "testimonial.updated": _broadcast_only,
    "testimonial.deleted": _broadcast_only,
    "blog_post.created": _broadcast_only,
    "blog_post.updated": _broadcast_only,
    "blog_post.deleted": _broadcast_only,
    "news.created": _broadcast_only,
    "news.updated": _broadcast_only,
    "news.deleted": _broadcast_only,
    "stats.updated": _broadcast_only,
    "event_offer.created": _broadcast_only,
    "event_offer.updated": _broadcast_only,
    "event_offer.deleted": _broadcast_only,
}

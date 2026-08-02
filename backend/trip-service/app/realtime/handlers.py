"""Registry of inbound-webhook handlers for trip-service.

Each handler receives (db, data) for one already-committed remote event and must
NOT call `enqueue_and_broadcast` itself — applying a synced change never re-emits
an outbound webhook, which is what prevents infinite loops between services.
"""
from sqlalchemy.orm import Session


def handle_trip_created(db: Session, data: dict) -> None:
    """Trip listings/pricing/availability are read live from we_travel_service's
    public API by the Trips site (see artchitectours-grid-journey/src/lib/api.ts),
    not mirrored into this service's own `trip.trips` table — so there is nothing
    to persist here. This handler exists purely so the event still flows through
    the inbox dedupe + local SSE broadcast below, giving any trip-service-hosted
    admin view (e.g. /api/v1/trip/trips) an instant live-update signal."""
    return None


def handle_trip_updated(db: Session, data: dict) -> None:
    return None


def handle_trip_deleted(db: Session, data: dict) -> None:
    return None


def handle_availability_updated(db: Session, data: dict) -> None:
    """Availability (available_slots/booked_slots) is read live from
    we_travel_service's public API, not mirrored here."""
    return None


def _broadcast_only(db: Session, data: dict) -> None:
    """Shared no-op for content owned by we_travel_service/tours_service and
    read live from their APIs rather than mirrored here — the event still flows
    through inbox dedupe + the local SSE broadcast below."""
    return None


HANDLERS = {
    "trip.created": handle_trip_created,
    "trip.updated": handle_trip_updated,
    "trip.deleted": handle_trip_deleted,
    "availability.updated": handle_availability_updated,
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

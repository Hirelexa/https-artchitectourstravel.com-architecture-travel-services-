"""Registry of inbound-webhook handlers for tours_service.

Each handler receives (db, data) for one already-committed remote event and must
NOT call `enqueue_and_broadcast` itself — applying a synced change never re-emits
an outbound webhook, which is what prevents infinite loops between services.
"""
from sqlalchemy.orm import Session


def handle_tour_created(db: Session, data: dict) -> None:
    """Tour offerings/pricing/availability are read live from we_travel_service's
    public API by the Tours site (architectural-canvas), not mirrored into this
    service's own tables — so there is nothing to persist here. This handler
    exists purely so the event still flows through the inbox dedupe + local SSE
    broadcast below."""
    return None


def handle_tour_updated(db: Session, data: dict) -> None:
    return None


def handle_tour_deleted(db: Session, data: dict) -> None:
    return None


def handle_destination_created(db: Session, data: dict) -> None:
    """Same rationale as handle_tour_created — destinations are read live from
    we_travel_service's public API, not mirrored here."""
    return None


def handle_destination_updated(db: Session, data: dict) -> None:
    return None


def handle_destination_deleted(db: Session, data: dict) -> None:
    return None


def handle_review_created(db: Session, data: dict) -> None:
    """we_travel_service's trip reviews (site_reviews) are read live from its own
    public API — this exists purely to drive the local SSE broadcast."""
    return None


def handle_review_updated(db: Session, data: dict) -> None:
    return None


def handle_review_deleted(db: Session, data: dict) -> None:
    return None


def handle_availability_updated(db: Session, data: dict) -> None:
    """Availability (available_slots/booked_slots) is read live from
    we_travel_service's public API, not mirrored here."""
    return None


HANDLERS = {
    "tour.created": handle_tour_created,
    "tour.updated": handle_tour_updated,
    "tour.deleted": handle_tour_deleted,
    "destination.created": handle_destination_created,
    "destination.updated": handle_destination_updated,
    "destination.deleted": handle_destination_deleted,
    "review.created": handle_review_created,
    "review.updated": handle_review_updated,
    "review.deleted": handle_review_deleted,
    "availability.updated": handle_availability_updated,
}

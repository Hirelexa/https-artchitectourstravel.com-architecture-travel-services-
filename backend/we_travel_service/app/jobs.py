"""Scheduled jobs for the Trips site (client feedback 02/11).

Run every few hours by main.py's in-process scheduler (the monolith never runs
the we_travel sub-app lifespan) and by Celery beat when that is deployed. Every
job is idempotent, so running it from both places is harmless.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from . import models

logger = logging.getLogger(__name__)

_OPEN_STATUSES = ("upcoming", "active", "published")


def mark_past_trips(db: Session) -> dict:
    """Open trips whose dates have all passed become PAST automatically
    (client definition: "an Open trip whose dates have passed is moved to Past
    trips — no manual step"). Catalogue trips and trips without dates are never
    touched."""
    from .crud import trip_type_of, _parse_trip_metadata, _status_key

    changed = []
    trips = db.query(models.Trip).all()
    for trip in trips:
        if _status_key(trip) not in _OPEN_STATUSES:
            continue
        metadata = _parse_trip_metadata(trip)
        if trip_type_of(trip, metadata) != "past":
            continue
        trip.status = models.TripStatus.PAST
        trip.updated_at = datetime.now(timezone.utc)
        changed.append(trip.slug or trip.id)
    if changed:
        db.commit()
        logger.info("mark_past_trips: %d trip(s) moved to PAST: %s", len(changed), changed)
    return {"moved_to_past": len(changed), "slugs": changed}


def run_scheduled_jobs() -> dict:
    """All periodic Trips-site jobs, each isolated so one failure doesn't stop the rest."""
    from .db_config import SessionLocal

    results: dict = {}
    db = SessionLocal()
    try:
        for name, fn in _jobs():
            try:
                results[name] = fn(db)
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                logger.exception("scheduled job %s failed", name)
                results[name] = {"error": str(exc)}
    finally:
        db.close()
    return results


def _jobs():
    jobs = [("mark_past_trips", mark_past_trips)]
    try:
        from .participant_tasks import send_stage_unlock_notifications

        jobs.append(("participant_task_notifications", send_stage_unlock_notifications))
    except Exception:  # noqa: BLE001
        logger.exception("participant task notifications unavailable")
    # CRM (platform tests 25/11 §3.2/§3.3): sync connected mailboxes that have
    # "Email sync" on, and (opt-in, CRM_TASK_REMINDER_EMAILS=1) task reminders.
    try:
        from .integrations.crm_mail import sync_all_mailboxes
        from .crm_links import send_task_reminders

        jobs.append(("crm_mail_sync", sync_all_mailboxes))
        jobs.append(("crm_task_reminders", send_task_reminders))
    except Exception:  # noqa: BLE001
        logger.exception("CRM jobs unavailable")
    # Payment / pre-departure reminders normally run from Celery beat (hourly).
    # They never actually sent before (TypeError, fixed in services.py), so
    # running them here too is opt-in: INPROCESS_BOOKING_REMINDERS=1 for
    # deployments without a Celery beat process.
    import os

    if os.getenv("INPROCESS_BOOKING_REMINDERS", "0") == "1":
        try:
            from .services import EmailService

            jobs.append(("booking_reminders", lambda db: EmailService.run_all_scheduled_reminders(db, target_days=7)))
        except Exception:  # noqa: BLE001
            logger.exception("booking reminders unavailable")
    return jobs

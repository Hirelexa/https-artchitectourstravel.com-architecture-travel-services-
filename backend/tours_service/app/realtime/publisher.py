"""Call `enqueue_and_broadcast` from route handlers right after `db.commit()` of the
change itself. It never gets called again while applying an *inbound* synced
change (see `receiver.py`) — that asymmetry is what keeps the mesh loop-free."""
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from .bus import SERVICE_NAME, publish_local
from .models import WebhookOutbox
from .schemas import ALL_SERVICES

logger = logging.getLogger(__name__)


def enqueue_and_broadcast(
    db: Session,
    event_type: str,
    data: dict,
    targets: set[str] | None = None,
    event_id: str | None = None,
) -> str:
    event_id = event_id or str(uuid.uuid4())
    occurred_at = datetime.now(timezone.utc)
    targets = targets if targets is not None else (ALL_SERVICES - {SERVICE_NAME})

    publish_local(event_type, data, event_id=event_id)

    payload = {
        "event_id": event_id,
        "event_type": event_type,
        "source_service": SERVICE_NAME,
        "occurred_at": occurred_at.isoformat(),
        "data": data,
    }

    outbox_ids = []
    for target in targets:
        row = WebhookOutbox(event_type=event_type, target_service=target, payload=payload)
        db.add(row)
        db.flush()
        outbox_ids.append(row.id)
    db.commit()

    for outbox_id in outbox_ids:
        import threading
        def dispatch(oid):
            try:
                from backend.workers.app.tasks import deliver_webhook_event
                deliver_webhook_event.delay(SERVICE_NAME, oid)
            except Exception:
                # No Celery worker/broker reachable — the outbox row stays "pending"
                # and a running worker will pick it up once it comes online.
                logger.warning("Could not dispatch deliver_webhook_event for outbox row %s", oid, exc_info=True)
        threading.Thread(target=dispatch, args=(outbox_id,), daemon=True).start()

    return event_id

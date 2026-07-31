import json
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db_config import get_db
from .bus import publish_local
from .handlers import HANDLERS
from .models import WebhookInbox
from .security import verify

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/webhooks/incoming")
async def receive_webhook(
    request: Request,
    db: Session = Depends(get_db),
    x_webhook_signature: str = Header(default=None),
):
    body = await request.body()
    if not verify(body, x_webhook_signature or ""):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")

    try:
        envelope = json.loads(body)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    event_id = envelope.get("event_id")
    event_type = envelope.get("event_type")
    source_service = envelope.get("source_service")
    data = envelope.get("data", {})
    if not event_id or not event_type:
        raise HTTPException(status_code=400, detail="Missing event_id/event_type")

    # Idempotency: event_id is the inbox primary key, so a redelivered webhook
    # (e.g. a retried delivery whose earlier response was lost) fails this insert
    # and is treated as a no-op instead of being processed twice.
    db.add(WebhookInbox(event_id=event_id, source_service=source_service, event_type=event_type))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"status": "duplicate", "event_id": event_id}

    handler = HANDLERS.get(event_type)
    if handler:
        try:
            handler(db, data)
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Webhook handler failed for event_type=%s event_id=%s", event_type, event_id)
            raise HTTPException(status_code=500, detail="Handler failed")

    publish_local(event_type, data, event_id=event_id)
    return {"status": "ok", "event_id": event_id}

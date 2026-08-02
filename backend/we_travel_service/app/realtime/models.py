import uuid

from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from ..db_config import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class WebhookOutbox(Base):
    """One row per (event, target service). Delivered by the Celery task
    `deliver_webhook_event` in backend/workers/app/tasks.py, with retry/backoff
    tracked via attempts/next_attempt_at."""

    __tablename__ = "webhook_outbox"

    id = Column(String, primary_key=True, default=_uuid)
    event_type = Column(String, nullable=False)
    target_service = Column(String, nullable=False)
    payload = Column(JSONB, nullable=False)
    status = Column(String, nullable=False, default="pending")  # pending|sent|failed
    attempts = Column(Integer, nullable=False, default=0)
    next_attempt_at = Column(DateTime(timezone=True), server_default=func.now())
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class WebhookInbox(Base):
    """Dedupe log for inbound webhooks. Primary-keyed on the sender's event_id so a
    redelivered (retried) webhook is a guaranteed no-op — this is what prevents
    duplicate processing and, combined with handlers never re-emitting outbound
    webhooks of their own, prevents infinite sync loops."""

    __tablename__ = "webhook_inbox"

    event_id = Column(String, primary_key=True)
    source_service = Column(String, nullable=False)
    event_type = Column(String, nullable=False)
    received_at = Column(DateTime(timezone=True), server_default=func.now())

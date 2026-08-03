import uuid

from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from ..db_config import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class WebhookOutbox(Base):
    """One row per (event, target service), in the `tours` schema (this service's
    Base already pins MetaData(schema="tours")). Delivered by the Celery task
    `deliver_webhook_event` in backend/workers/app/tasks.py."""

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
    """Dedupe log for inbound webhooks — see we_travel_service/app/realtime/models.py
    for the rationale (event_id as primary key makes redelivery a guaranteed no-op)."""

    __tablename__ = "webhook_inbox"

    event_id = Column(String, primary_key=True)
    source_service = Column(String, nullable=False)
    event_type = Column(String, nullable=False)
    received_at = Column(DateTime(timezone=True), server_default=func.now())

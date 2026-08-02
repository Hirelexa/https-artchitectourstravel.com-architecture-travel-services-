"""Redis pub/sub glue: publishing a change locally is what makes this service's own
SSE stream (`stream.py`) push it to connected browsers instantly, regardless of
whether the change originated here or arrived via an inbound webhook."""
import json
import uuid
from datetime import datetime, timezone

import redis
import redis.asyncio as aioredis

from ..config import settings

SERVICE_NAME = "we_travel"
CHANNEL = f"realtime:{SERVICE_NAME}"

_sync_client: redis.Redis | None = None
_async_client: "aioredis.Redis | None" = None


def get_sync_redis() -> redis.Redis:
    global _sync_client
    if _sync_client is None:
        # protocol=2 (RESP2) works against every Redis-compatible server, not just
        # ones new enough to support the RESP3 HELLO handshake redis-py defaults to.
        _sync_client = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True, protocol=2)
    return _sync_client


def get_async_redis() -> "aioredis.Redis":
    global _async_client
    if _async_client is None:
        _async_client = aioredis.from_url(settings.REDIS_URL, decode_responses=True, protocol=2)
    return _async_client


def publish_local(event_type: str, data: dict, event_id: str | None = None) -> None:
    message = {
        "event_id": event_id or str(uuid.uuid4()),
        "event_type": event_type,
        "source_service": SERVICE_NAME,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "data": data,
    }
    try:
        get_sync_redis().publish(CHANNEL, json.dumps(message, default=str))
    except Exception:
        # Redis being briefly unavailable must never break the business request
        # that triggered this broadcast — the frontend simply misses one live
        # update and will pick up the change on its next normal fetch.
        pass

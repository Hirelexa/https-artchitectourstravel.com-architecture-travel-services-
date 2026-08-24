"""A minimal in-process sliding-window rate limiter for this service's
public, unauthenticated endpoints (plan Step 10/26 — form submission,
and any other public endpoint that needs it going forward).

In-process/in-memory by design, matching this app's current single-process
deployment topology (see the architecture audit — everything runs inside one
combined FastAPI process). If this service is ever scaled to multiple
instances, this needs to move to a shared store (Redis, which is already a
dependency elsewhere in this codebase) — flagged here rather than silently
producing a limiter that only works per-instance.
"""
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Tuple

from fastapi import HTTPException, Request

from .config import settings

_hits: Dict[str, Deque[float]] = defaultdict(deque)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def check_rate_limit(
    request: Request,
    key_suffix: str,
    max_requests: int | None = None,
    window_seconds: int | None = None,
) -> None:
    """Raises HTTPException(429) if this client has exceeded max_requests
    within window_seconds for this key_suffix (e.g. a specific form's id)."""
    max_requests = max_requests if max_requests is not None else settings.PUBLIC_ENDPOINT_RATE_LIMIT_MAX
    window_seconds = window_seconds if window_seconds is not None else settings.PUBLIC_ENDPOINT_RATE_LIMIT_WINDOW_SECONDS

    key = f"{_client_ip(request)}:{key_suffix}"
    now = time.monotonic()
    hits = _hits[key]
    while hits and now - hits[0] > window_seconds:
        hits.popleft()
    if len(hits) >= max_requests:
        raise HTTPException(status_code=429, detail="Too many requests — please try again later")
    hits.append(now)

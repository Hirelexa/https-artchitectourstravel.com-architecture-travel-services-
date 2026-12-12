"""Public URLs in everything we send to customers and staff (emails, PDFs,
payment pages): ONE place, driven by environment variables.

    TRIPS_SITE_URL   the public website customers use, e.g. https://artchitectourstravel.com
                     → trip pages, "View your trip itinerary", task pages, newsletter links.
    APP_URL          the public https URL of this API, e.g. https://api.artchitectours.com
                     → invoice PDFs, uploaded task files, payment webhooks.
                     PUBLIC_BASE_URL (the uploads origin) is the same host and wins when set.
    CRM_ADMIN_URL    the Admin Portal (falls back to FRONTEND_URL) → staff links.

QA 12/12 #1: TRIPS_SITE_URL silently defaulted to http://localhost:8080, so the
"View Full Trip Itinerary" button of the booking voucher opened localhost on the
customer's phone. Now:

* development / test (APP_ENV = development, dev, local, test, testing): a
  missing value falls back to the local dev servers, as before;
* anywhere else (production, or APP_ENV unset) a missing, relative or localhost
  value is an ERROR: it is logged at startup and the first time a link needs it,
  and the helpers return None — the email is still sent but without that
  button, instead of with a link nobody can open.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import threading
from typing import Optional
from urllib.parse import urlparse

from .config import settings

# uvicorn's error logger is the one the container logs always show.
logger = logging.getLogger("uvicorn.error")

DEV_ENVS = {"development", "dev", "local", "test", "testing"}

_DEV_DEFAULTS = {
    "TRIPS_SITE_URL": "http://localhost:8080",
    "APP_URL": "http://localhost:8000",
    "CRM_ADMIN_URL": "http://localhost:5175",
}
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}

_reported: set = set()
_reported_lock = threading.Lock()


def is_dev() -> bool:
    """Only an explicit development/test APP_ENV counts: Settings.APP_ENV
    defaults to "development", so an unset variable must not."""
    return (os.getenv("APP_ENV") or "").strip().lower() in DEV_ENVS


def _report(name: str, problem: str, once: bool = True) -> None:
    if once:
        with _reported_lock:
            if (name, problem) in _reported:
                return
            _reported.add((name, problem))
    logger.error(
        "[public URLs] %s %s (APP_ENV=%r). Links that need it are left out of emails. "
        "Set %s to the public https URL in the production .env and restart the containers.",
        name, problem, os.getenv("APP_ENV") or "unset", name,
    )


def _problem(value: str) -> Optional[str]:
    p = urlparse(value)
    if p.scheme not in ("http", "https") or not p.hostname:
        return f"is {value!r}, not an absolute http(s) URL"
    if p.hostname in _LOCAL_HOSTS and not is_dev():
        return f"points at {value!r} (localhost)"
    return None


def _base(name: str, *candidates: Optional[str], once: bool = True) -> Optional[str]:
    value = next((str(c).strip().rstrip("/") for c in candidates if c and str(c).strip()), "")
    if not value:
        if is_dev():
            return _DEV_DEFAULTS[name]
        _report(name, "is not set", once)
        return None
    problem = _problem(value)
    if problem:
        _report(name, problem, once)
        return None
    return value


def _join(base: Optional[str], path: str) -> Optional[str]:
    if base is None:
        return None
    if not path:
        return base
    return f"{base}/{path.lstrip('/')}"


def trips_site_base(once: bool = True) -> Optional[str]:
    return _base("TRIPS_SITE_URL", getattr(settings, "TRIPS_SITE_URL", None), once=once)


def site_url(path: str = "") -> Optional[str]:
    """Absolute URL on the public website, or None when it is not configured."""
    return _join(trips_site_base(), path)


def api_base(once: bool = True) -> Optional[str]:
    return _base("APP_URL", getattr(settings, "PUBLIC_BASE_URL", None), getattr(settings, "APP_URL", None), once=once)


def api_url(path: str = "") -> Optional[str]:
    """Absolute URL of this API (mounted under /we-travel), or None."""
    return _join(api_base(), path)


def admin_url(path: str = "") -> Optional[str]:
    """Absolute URL in the Admin Portal, or None."""
    return _join(_base("CRM_ADMIN_URL", os.getenv("CRM_ADMIN_URL"), getattr(settings, "FRONTEND_URL", None)), path)


def check_public_urls() -> list[str]:
    """Startup check: names of the settings that are unusable here (logged as
    ERROR). Empty in development."""
    bad = []
    if trips_site_base(once=False) is None:
        bad.append("TRIPS_SITE_URL")
    if api_base(once=False) is None:
        bad.append("APP_URL")
    return bad


# ── Private booking links ("View your trip itinerary") ───────────────────────
# Stateless signed token: "<kind>.<booking id>.<signature>". The booking id
# alone is not enough to open the page — the signature needs SECRET_KEY, so a
# link cannot be guessed. Rotating SECRET_KEY invalidates the links already sent.
_TOKEN_KINDS = {"m": "mot", "t": "trip"}
_TOKEN_PREFIX = {v: k for k, v in _TOKEN_KINDS.items()}


def _sign(payload: str) -> str:
    key = (getattr(settings, "SECRET_KEY", "") or "").encode()
    digest = hmac.new(key, f"my-trip:{payload}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest[:18]).decode().rstrip("=")


def itinerary_token(kind: str, booking_id: str) -> str:
    payload = f"{_TOKEN_PREFIX[kind]}.{booking_id}"
    return f"{payload}.{_sign(payload)}"


def parse_itinerary_token(token: str) -> Optional[tuple[str, str]]:
    """(kind, booking_id) of a valid token, else None."""
    parts = (token or "").split(".")
    if len(parts) != 3 or parts[0] not in _TOKEN_KINDS or not parts[1] or len(parts[1]) > 64:
        return None
    payload = f"{parts[0]}.{parts[1]}"
    if not hmac.compare_digest(_sign(payload), parts[2]):
        return None
    return _TOKEN_KINDS[parts[0]], parts[1]


def itinerary_url(kind: str, booking_id: str) -> Optional[str]:
    """The booking's private itinerary page on the website (/my-trip/<token>)."""
    return site_url(f"/my-trip/{itinerary_token(kind, booking_id)}")

"""Live Google reviews for the public Trips site's Reviews section.

Client feedback 27/10 #6.3 and 02/12 §1.1 / §1.2 ("only 4 reviews, none newer
than 2020, while Google lists 38").

Two Google sources, tried in this order when configured (config.py):

1. **Google Business Profile API** (``GOOGLE_BUSINESS_ACCOUNT_ID`` /
   ``GOOGLE_BUSINESS_LOCATION_ID`` / ``GOOGLE_BUSINESS_REFRESH_TOKEN``) — the
   only Google API that returns *all* of a business's reviews: pages of up to
   50 (``nextPageToken``), plus ``averageRating`` / ``totalReviewCount``. Needs
   the profile owner/manager's OAuth refresh token (scope ``business.manage``)
   and Business Profile API access approved by Google for the Cloud project.
2. **Places API** (``GOOGLE_PLACES_API_KEY`` / ``GOOGLE_PLACE_ID``) — Google
   returns at most 5 reviews per request. The legacy Place Details endpoint is
   asked twice (``reviews_sort=newest`` and ``most_relevant``), merged and
   de-duplicated → up to 10 distinct reviews, newest included. Cloud projects
   created after March 2025 cannot enable the legacy API (``REQUEST_DENIED``);
   the code then uses Places API (New), which returns 5 and has no sort option.

Neither configured → ``None`` and the website shows only the reviews entered
in Admin → Content → Reviews.

Reviews are returned in the reviewer's own words (no Google translation; the
Business Profile "(Translated by Google) … (Original) …" comments keep the
original part). Rating-only reviews (stars, no text) are not listed — there is
nothing to show on a card — but they are counted (``rating_only``) and are part
of Google's total in the summary.

Everything is cached in memory (``CACHE_TTL_SECONDS``): reviews change rarely
and Google bills per request. When a refresh fails, the last good copy keeps
being served and no new attempt is made for ``RETRY_AFTER_FAILURE_SECONDS``.

``python -m backend.we_travel_service.app.utils.google_reviews`` prints the
configuration status and, once a Business Profile refresh token is set, the
accounts / locations it can read (to find the two ids).
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from ..config import settings

logger = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 6 * 60 * 60          # Google data refreshed every 6 hours
RETRY_AFTER_FAILURE_SECONDS = 10 * 60    # don't hammer Google while it fails
GBP_PAGE_SIZE = 50                       # Business Profile API maximum
GBP_MAX_PAGES = 40                       # safety stop (2,000 reviews)
TIMEOUT = 10.0

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GBP_REVIEWS_URL = "https://mybusiness.googleapis.com/v4/accounts/{account}/locations/{location}/reviews"
GBP_ACCOUNTS_URL = "https://mybusinessaccountmanagement.googleapis.com/v1/accounts"
GBP_LOCATIONS_URL = "https://mybusinessbusinessinformation.googleapis.com/v1/{account}/locations"
PLACES_LEGACY_URL = "https://maps.googleapis.com/maps/api/place/details/json"
PLACES_NEW_URL = "https://places.googleapis.com/v1/places/{place_id}"

STAR_RATINGS = {"ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5}

_lock = threading.Lock()
_cache: dict[str, Any] = {"data": None, "fetched_at": 0.0, "failed_at": 0.0, "error": None}
_token: dict[str, Any] = {"access_token": None, "expires_at": 0.0}


class GoogleReviewsError(Exception):
    def __init__(self, message: str, status: Optional[str] = None):
        super().__init__(message)
        self.status = status


# ───────────────────────────────────────────── configuration

def _plain_id(value: str, prefix: str) -> str:
    value = (value or "").strip().strip("/")
    if "/" in value:  # "accounts/123/locations/456" or "locations/456"
        parts = value.split("/")
        if prefix in parts and parts.index(prefix) + 1 < len(parts):
            return parts[parts.index(prefix) + 1]
        return parts[-1]
    return value


def _gbp_client() -> tuple[str, str]:
    client_id = (settings.GOOGLE_BUSINESS_CLIENT_ID or os.getenv("GOOGLE_CLIENT_ID") or "").strip()
    secret = (settings.GOOGLE_BUSINESS_CLIENT_SECRET or os.getenv("GOOGLE_CLIENT_SECRET") or "").strip()
    return client_id, secret


def business_profile_configured() -> bool:
    client_id, secret = _gbp_client()
    return bool(
        settings.GOOGLE_BUSINESS_ACCOUNT_ID.strip()
        and settings.GOOGLE_BUSINESS_LOCATION_ID.strip()
        and settings.GOOGLE_BUSINESS_REFRESH_TOKEN.strip()
        and client_id
        and secret
    )


def places_configured() -> bool:
    return bool(settings.GOOGLE_PLACES_API_KEY.strip() and settings.GOOGLE_PLACE_ID.strip())


def is_configured() -> bool:
    return business_profile_configured() or places_configured()


def reset_cache() -> None:
    """Forget cached reviews and the OAuth access token (tests, config change)."""
    with _lock:
        _cache.update(data=None, fetched_at=0.0, failed_at=0.0, error=None)
        _token.update(access_token=None, expires_at=0.0)


# ───────────────────────────────────────────── helpers

def _review_id(*parts: Any) -> str:
    raw = "|".join(str(p or "") for p in parts)
    return "google-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _rfc3339_to_epoch(value: Optional[str]) -> Optional[int]:
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    # Python < 3.11 rejects more than 6 fractional digits ("…:00.123456789Z").
    text = re.sub(r"(\.\d{6})\d+", r"\1", text)
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return int(stamp.timestamp())


_TRANSLATED = "(Translated by Google)"
_ORIGINAL = "(Original)"


def original_comment(comment: Optional[str]) -> str:
    """Business Profile comments of reviews in another language arrive as
    "(Translated by Google) <translation>\\n\\n(Original)\\n<original>" (or the
    other way round). Keep the reviewer's own words."""
    text = (comment or "").strip()
    if _ORIGINAL in text:
        after = text.split(_ORIGINAL, 1)[1]
        return after.split(_TRANSLATED, 1)[0].strip()
    if _TRANSLATED in text:
        return text.split(_TRANSLATED, 1)[0].strip()
    return text


def _finish(reviews: list[dict], **summary: Any) -> dict:
    """Split listable reviews (with text) from rating-only ones; newest first."""
    with_text = [r for r in reviews if (r.get("content") or "").strip()]
    with_text.sort(key=lambda r: r.get("created_at") or 0, reverse=True)
    return {
        "reviews": with_text,
        "rating_only": len(reviews) - len(with_text),
        "rating": summary.get("rating"),
        "total": summary.get("total"),
        "url": summary.get("url"),
    }


# ───────────────────────────────────────────── Google Business Profile API

def _gbp_access_token(force: bool = False) -> str:
    now = time.time()
    if not force and _token["access_token"] and now < _token["expires_at"] - 60:
        return _token["access_token"]
    client_id, secret = _gbp_client()
    resp = httpx.post(
        GOOGLE_TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": secret,
            "refresh_token": settings.GOOGLE_BUSINESS_REFRESH_TOKEN.strip(),
            "grant_type": "refresh_token",
        },
        timeout=TIMEOUT,
    )
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if resp.status_code != 200 or not body.get("access_token"):
        raise GoogleReviewsError(
            f"OAuth token refresh failed (HTTP {resp.status_code}: {body.get('error') or 'no access_token'})",
            status=body.get("error"),
        )
    _token["access_token"] = body["access_token"]
    _token["expires_at"] = now + int(body.get("expires_in") or 3600)
    return _token["access_token"]


def _gbp_get(url: str, params: Optional[dict] = None) -> dict:
    """GET with the owner's access token; one forced token refresh on 401."""
    token = _gbp_access_token()
    for attempt in (1, 2):
        resp = httpx.get(url, params=params, headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT)
        if resp.status_code == 401 and attempt == 1:
            token = _gbp_access_token(force=True)
            continue
        if resp.status_code != 200:
            try:
                err = resp.json().get("error", {})
            except ValueError:
                err = {}
            message = err.get("message") if isinstance(err, dict) else str(err)
            raise GoogleReviewsError(
                f"Business Profile API HTTP {resp.status_code}: {message or resp.reason_phrase}",
                status=err.get("status") if isinstance(err, dict) else None,
            )
        return resp.json()
    raise GoogleReviewsError("Business Profile API: unauthorised after token refresh")


def _map_gbp_review(r: dict) -> dict:
    reviewer = r.get("reviewer") or {}
    anonymous = bool(reviewer.get("isAnonymous"))
    name = "" if anonymous else (reviewer.get("displayName") or "").strip()
    # updateTime = date Google Maps shows (it changes only when the reviewer edits).
    stamp = _rfc3339_to_epoch(r.get("updateTime")) or _rfc3339_to_epoch(r.get("createTime"))
    return {
        "id": _review_id("gbp", r.get("reviewId") or r.get("name")),
        "author_name": name or "Google user",
        "content": original_comment(r.get("comment")),
        "rating": STAR_RATINGS.get(str(r.get("starRating") or "").upper()),
        "created_at": stamp,
        "relative_time": None,
        "author_url": None,
    }


def _fetch_business_profile() -> dict:
    url = GBP_REVIEWS_URL.format(
        account=_plain_id(settings.GOOGLE_BUSINESS_ACCOUNT_ID, "accounts"),
        location=_plain_id(settings.GOOGLE_BUSINESS_LOCATION_ID, "locations"),
    )
    reviews: list[dict] = []
    seen: set[str] = set()
    rating = total = None
    page_token: Optional[str] = None
    for _page in range(GBP_MAX_PAGES):
        params: dict[str, Any] = {"pageSize": GBP_PAGE_SIZE, "orderBy": "updateTime desc"}
        if page_token:
            params["pageToken"] = page_token
        body = _gbp_get(url, params)
        if rating is None and body.get("averageRating") is not None:
            rating = round(float(body["averageRating"]), 1)
        if total is None and body.get("totalReviewCount") is not None:
            total = int(body["totalReviewCount"])
        for raw in body.get("reviews") or []:
            item = _map_gbp_review(raw)
            if item["id"] not in seen:
                seen.add(item["id"])
                reviews.append(item)
        page_token = body.get("nextPageToken")
        if not page_token:
            break
    else:
        logger.warning("Google Business Profile reviews: stopped after %s pages", GBP_MAX_PAGES)
    return _finish(reviews, rating=rating, total=total, url=None)


def list_business_locations() -> list[dict]:
    """Accounts and locations the refresh token can read (setup helper)."""
    out = []
    accounts = _gbp_get(GBP_ACCOUNTS_URL).get("accounts") or []
    for acc in accounts:
        locs = _gbp_get(
            GBP_LOCATIONS_URL.format(account=acc.get("name")),
            {"readMask": "name,title,storefrontAddress", "pageSize": 100},
        ).get("locations") or []
        for loc in locs or [{}]:
            out.append({
                "account": acc.get("name"),
                "account_name": acc.get("accountName"),
                "location": loc.get("name"),
                "title": loc.get("title"),
            })
    return out


# ───────────────────────────────────────────── Places API

def _map_places_legacy(r: dict) -> dict:
    stamp = r.get("time")
    return {
        "id": _review_id("places", r.get("author_url") or r.get("author_name"), stamp),
        "author_name": (r.get("author_name") or "").strip() or "Google user",
        "content": (r.get("text") or "").strip(),
        "rating": r.get("rating"),
        "created_at": int(stamp) if stamp else None,
        "relative_time": r.get("relative_time_description"),
        "author_url": r.get("author_url"),
    }


def _fetch_places_legacy() -> dict:
    """Newest 5 + most relevant 5, merged and de-duplicated (max 10)."""
    merged: dict[str, dict] = {}
    rating = total = url = None
    for i, sort in enumerate(("newest", "most_relevant")):
        resp = httpx.get(
            PLACES_LEGACY_URL,
            params={
                "place_id": settings.GOOGLE_PLACE_ID.strip(),
                "fields": "reviews,rating,user_ratings_total,url" if i == 0 else "reviews",
                "reviews_sort": sort,
                "reviews_no_translations": "true",
                "key": settings.GOOGLE_PLACES_API_KEY.strip(),
            },
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        body = resp.json()
        status = body.get("status")
        if status != "OK":
            if i == 0:
                raise GoogleReviewsError(f"Places API: {status} {body.get('error_message') or ''}".strip(), status=status)
            break  # keep the newest ones already fetched
        result = body.get("result") or {}
        if i == 0:
            rating = result.get("rating")
            total = result.get("user_ratings_total")
            url = result.get("url")
        for raw in result.get("reviews") or []:
            item = _map_places_legacy(raw)
            merged.setdefault(item["id"], item)
    return _finish(list(merged.values()), rating=rating, total=total, url=url)


def _fetch_places_new() -> dict:
    """Places API (New): 5 reviews, Google's own order (no sort option)."""
    resp = httpx.get(
        PLACES_NEW_URL.format(place_id=settings.GOOGLE_PLACE_ID.strip()),
        headers={
            "X-Goog-Api-Key": settings.GOOGLE_PLACES_API_KEY.strip(),
            "X-Goog-FieldMask": "rating,userRatingCount,googleMapsUri,reviews",
        },
        timeout=TIMEOUT,
    )
    if resp.status_code != 200:
        try:
            err = resp.json().get("error", {})
        except ValueError:
            err = {}
        raise GoogleReviewsError(f"Places API (New) HTTP {resp.status_code}: {err.get('message') or ''}".strip(),
                                 status=err.get("status"))
    body = resp.json()
    reviews = []
    for r in body.get("reviews") or []:
        author = r.get("authorAttribution") or {}
        text = (r.get("originalText") or {}).get("text") or (r.get("text") or {}).get("text") or ""
        stamp = _rfc3339_to_epoch(r.get("publishTime"))
        reviews.append({
            "id": _review_id("places", author.get("uri") or author.get("displayName"), stamp),
            "author_name": (author.get("displayName") or "").strip() or "Google user",
            "content": text.strip(),
            "rating": r.get("rating"),
            "created_at": stamp,
            "relative_time": r.get("relativePublishTimeDescription"),
            "author_url": author.get("uri"),
        })
    return _finish(reviews, rating=body.get("rating"), total=body.get("userRatingCount"), url=body.get("googleMapsUri"))


def _fetch_places() -> dict:
    try:
        data = _fetch_places_legacy()
        data["api"] = "places"
        return data
    except GoogleReviewsError as exc:
        if exc.status != "REQUEST_DENIED":
            raise
        logger.info("Places API (legacy) denied (%s) — trying Places API (New)", exc)
    data = _fetch_places_new()
    data["api"] = "places_new"
    return data


# ───────────────────────────────────────────── cache + public API

def _load() -> Optional[dict]:
    """Cached snapshot {api, reviews, rating_only, rating, total, url,
    fetched_at} from the first configured source that answers; on failure the
    last good snapshot (or None)."""
    if not is_configured():
        return None
    if not _is_stale(time.time()):
        return _cache["data"]
    # Stale: ONE thread refreshes from Google (up to ~40 pages + Places, 10 s
    # timeouts each); every other request keeps serving the last good copy
    # instead of queueing behind it. Only when nothing is cached yet do
    # requests wait for the first fetch.
    if _cache["data"] is not None:
        if not _lock.acquire(blocking=False):
            return _cache["data"]
    else:
        _lock.acquire()
    try:
        now = time.time()
        if not _is_stale(now):  # another thread refreshed while we waited
            return _cache["data"]
        return _refresh(now)
    finally:
        _lock.release()


def _is_stale(now: float) -> bool:
    if _cache["data"] is not None and now - _cache["fetched_at"] < CACHE_TTL_SECONDS:
        return False
    if _cache["failed_at"] and now - _cache["failed_at"] < RETRY_AFTER_FAILURE_SECONDS:
        return False
    return True


def _refresh(now: float) -> Optional[dict]:
    """Fetch from the configured sources (caller holds ``_lock``)."""
    cached = _cache["data"]
    errors = []
    if business_profile_configured():
        try:
            data = _fetch_business_profile()
            data["api"] = "business_profile"
            return _store(data, now)
        except Exception as exc:  # noqa: BLE001 — any failure → fallback
            logger.warning("Google Business Profile reviews unavailable: %s", exc)
            errors.append(f"business_profile: {exc}")
            if cached is not None and cached.get("api") == "business_profile":
                # All the reviews from the last good fetch beat 5 from Places.
                return _failed(now, errors, cached)
    if places_configured():
        try:
            return _store(_fetch_places(), now)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Google Places reviews unavailable: %s", exc)
            errors.append(f"places: {exc}")
    return _failed(now, errors, cached)


def _store(data: dict, now: float) -> dict:
    data["fetched_at"] = now
    _cache.update(data=data, fetched_at=now, failed_at=0.0, error=None)
    return data


def _failed(now: float, errors: list[str], cached: Optional[dict]) -> Optional[dict]:
    _cache.update(failed_at=now, error="; ".join(errors) or None)
    return cached


def fetch_google_reviews() -> Optional[list[dict]]:
    """[{id, author_name, content, rating, created_at (epoch s), relative_time,
    author_url}] newest first, or None when not configured / unavailable."""
    data = _load()
    return list(data["reviews"]) if data else None


def fetch_google_summary() -> Optional[dict]:
    """{"rating": 4.9, "total": 38, "url": …, "api": "business_profile"} from
    the same source as the reviews, or None when not configured / unavailable."""
    data = _load()
    if not data:
        return None
    url = data.get("url")
    if not url and settings.GOOGLE_PLACE_ID.strip():
        url = f"https://www.google.com/maps/place/?q=place_id:{settings.GOOGLE_PLACE_ID.strip()}"
    return {"rating": data.get("rating"), "total": data.get("total"), "url": url, "api": data.get("api")}


def google_status() -> dict:
    """Admin view: which Google source is configured / live and why not."""
    data = _load()
    fetched = data.get("fetched_at") if data else None
    return {
        "configured": {
            "business_profile": business_profile_configured(),
            "places": places_configured(),
        },
        "active": data.get("api") if data else None,
        "reviews_listed": len(data["reviews"]) if data else 0,
        "rating_only": data.get("rating_only", 0) if data else 0,
        "rating": data.get("rating") if data else None,
        "total": data.get("total") if data else None,
        "fetched_at": datetime.fromtimestamp(fetched, tz=timezone.utc).isoformat() if fetched else None,
        "error": _cache.get("error"),
    }


if __name__ == "__main__":  # pragma: no cover — setup helper
    import json

    print(json.dumps(google_status(), indent=2))
    if settings.GOOGLE_BUSINESS_REFRESH_TOKEN.strip() and all(_gbp_client()):
        try:
            print(json.dumps(list_business_locations(), indent=2))
        except GoogleReviewsError as exc:
            print(f"Cannot list Business Profile locations: {exc}")

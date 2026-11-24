"""Google Places reviews for the public Trips site's Reviews section.

Only active when GOOGLE_PLACES_API_KEY and GOOGLE_PLACE_ID are configured;
otherwise callers should fall back to the manually-entered SiteReview list.
Results are cached in-memory for CACHE_TTL_SECONDS since Places API has a
request quota and reviews change infrequently.
"""
import time
from typing import Optional

import httpx

from ..config import settings

CACHE_TTL_SECONDS = 60 * 60  # 1 hour
_cache: dict = {"reviews": None, "fetched_at": 0.0}


def is_configured() -> bool:
    return bool(settings.GOOGLE_PLACES_API_KEY and settings.GOOGLE_PLACE_ID)


def fetch_google_reviews() -> Optional[list[dict]]:
    """Returns a list of {author_name, content, rating, relative_time, created_at}
    dicts, or None if not configured / the request fails."""
    if not is_configured():
        return None

    now = time.time()
    if _cache["reviews"] is not None and (now - _cache["fetched_at"]) < CACHE_TTL_SECONDS:
        return _cache["reviews"]

    try:
        resp = httpx.get(
            "https://maps.googleapis.com/maps/api/place/details/json",
            params={
                "place_id": settings.GOOGLE_PLACE_ID,
                "fields": "review",
                "key": settings.GOOGLE_PLACES_API_KEY,
            },
            timeout=8.0,
        )
        resp.raise_for_status()
        body = resp.json()
        if body.get("status") != "OK":
            return _cache["reviews"]
        raw_reviews = body.get("result", {}).get("reviews", [])
        reviews = [
            {
                "author_name": r.get("author_name") or "Google User",
                "content": r.get("text") or "",
                "rating": r.get("rating"),
                "relative_time": r.get("relative_time_description"),
                "created_at": r.get("time"),
            }
            for r in raw_reviews
            if r.get("text")
        ]
        _cache["reviews"] = reviews
        _cache["fetched_at"] = now
        return reviews
    except Exception:
        # Network hiccup or quota issue — serve the last good cache if any,
        # otherwise the caller falls back to SiteReview.
        return _cache["reviews"]


# ── Rating + total review count (client feedback 27/10 #6.3) ────────────────
# The site used to show the number of reviews *returned* (Places returns at
# most 5) or the number of manual reviews, never Google's real total. The
# Place Details fields below give the real total and rating; cached for a day.
SUMMARY_TTL_SECONDS = 24 * 60 * 60
_summary_cache: dict = {"value": None, "fetched_at": 0.0}


def fetch_google_summary() -> Optional[dict]:
    """{"rating": 5.0, "total": 38, "url": "https://maps.google.com/?cid=…"}
    from Google, or None when not configured / unavailable."""
    if not is_configured():
        return None
    now = time.time()
    if _summary_cache["value"] is not None and (now - _summary_cache["fetched_at"]) < SUMMARY_TTL_SECONDS:
        return _summary_cache["value"]
    try:
        resp = httpx.get(
            "https://maps.googleapis.com/maps/api/place/details/json",
            params={
                "place_id": settings.GOOGLE_PLACE_ID,
                "fields": "rating,user_ratings_total,url",
                "key": settings.GOOGLE_PLACES_API_KEY,
            },
            timeout=8.0,
        )
        resp.raise_for_status()
        body = resp.json()
        if body.get("status") != "OK":
            return _summary_cache["value"]
        result = body.get("result", {})
        value = {
            "rating": result.get("rating"),
            "total": result.get("user_ratings_total"),
            "url": result.get("url") or f"https://www.google.com/maps/place/?q=place_id:{settings.GOOGLE_PLACE_ID}",
        }
        _summary_cache["value"] = value
        _summary_cache["fetched_at"] = now
        return value
    except Exception:
        return _summary_cache["value"]

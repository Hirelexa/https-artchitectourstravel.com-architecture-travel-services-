"""Search Console, GA4 and PageSpeed for SEO Management — Phase 6.

Optional and driven by configuration (never credentials in code). Without it
every report says "not connected" — no placeholder numbers.

Google access (either):
  GOOGLE_SEO_SERVICE_ACCOUNT_JSON   service-account key: the JSON itself or a
                                    file path. Add the service account's email
                                    as a user of the Search Console properties
                                    (Restricted) and the GA4 properties (Viewer).
  GOOGLE_SEO_REFRESH_TOKEN          or an OAuth refresh token (scopes
                                    webmasters.readonly + analytics.readonly)
                                    with GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET.
Properties per website:
  GSC_PROPERTY_TRIPS, GSC_PROPERTY_TOURS   e.g. "sc-domain:artchitectours.com"
                                           or "https://www.artchitectours.com/"
  GA4_PROPERTY_TRIPS, GA4_PROPERTY_TOURS   numeric GA4 property id
  GA4_ENQUIRY_EVENTS   comma list, default "generate_lead"
  GA4_BOOKING_EVENTS   comma list, default "purchase"
PageSpeed Insights (mobile check of a landing page): works without a key at
a low quota; PAGESPEED_API_KEY raises it.

Results are cached 6 hours in seo_performance_metrics; ``refresh`` re-reads.
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from . import models

logger = logging.getLogger(__name__)
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPES = "https://www.googleapis.com/auth/webmasters.readonly https://www.googleapis.com/auth/analytics.readonly"
CACHE_HOURS = 6
_token: dict = {}


class AnalyticsError(RuntimeError):
    pass


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def _service_account() -> Optional[dict]:
    raw = _env("GOOGLE_SEO_SERVICE_ACCOUNT_JSON")
    if not raw:
        return None
    try:
        if not raw.startswith("{") and os.path.exists(raw):
            with open(raw, encoding="utf-8") as fh:
                raw = fh.read()
        data = json.loads(raw)
        return data if data.get("client_email") and data.get("private_key") else None
    except (OSError, ValueError):
        return None


def credentials_status() -> dict:
    if _service_account():
        return {"ok": True, "mode": "service account", "account": _service_account()["client_email"]}
    if _env("GOOGLE_SEO_REFRESH_TOKEN") and _env("GOOGLE_CLIENT_ID") and _env("GOOGLE_CLIENT_SECRET"):
        return {"ok": True, "mode": "OAuth refresh token"}
    return {"ok": False, "reason": "No Google credentials configured (GOOGLE_SEO_SERVICE_ACCOUNT_JSON)."}


def status(site: str) -> dict:
    cred = credentials_status()
    gsc = _env(f"GSC_PROPERTY_{site.upper()}")
    ga4 = _env(f"GA4_PROPERTY_{site.upper()}")
    return {
        "credentials": cred,
        "gsc": {"connected": bool(cred["ok"] and gsc), "property": gsc or None,
                "reason": None if gsc else f"GSC_PROPERTY_{site.upper()} is not set."},
        "ga4": {"connected": bool(cred["ok"] and ga4), "property": ga4 or None,
                "reason": None if ga4 else f"GA4_PROPERTY_{site.upper()} is not set."},
    }


def _post(url: str, body, headers: Optional[dict] = None, form: bool = False, timeout: int = 30) -> dict:
    data = urllib.parse.urlencode(body).encode() if form else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": "application/x-www-form-urlencoded" if form else "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:300].decode("utf-8", "replace")
        raise AnalyticsError(f"Google answered {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise AnalyticsError(f"Google could not be reached: {exc}") from exc


def access_token() -> str:
    if _token.get("value") and _token.get("exp", 0) > time.time() + 60:
        return _token["value"]
    sa = _service_account()
    if sa:
        import jwt  # pyjwt (requirements.txt), RS256 with cryptography

        now = int(time.time())
        assertion = jwt.encode({"iss": sa["client_email"], "scope": SCOPES, "aud": TOKEN_URL, "iat": now, "exp": now + 3600},
                               sa["private_key"], algorithm="RS256")
        res = _post(TOKEN_URL, {"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion}, form=True)
    elif _env("GOOGLE_SEO_REFRESH_TOKEN"):
        res = _post(TOKEN_URL, {"grant_type": "refresh_token", "refresh_token": _env("GOOGLE_SEO_REFRESH_TOKEN"),
                                "client_id": _env("GOOGLE_CLIENT_ID"), "client_secret": _env("GOOGLE_CLIENT_SECRET")}, form=True)
    else:
        raise AnalyticsError("No Google credentials configured.")
    _token.update(value=res["access_token"], exp=time.time() + int(res.get("expires_in", 3600)))
    return _token["value"]


# ─────────────────────────────────────────────────────────── cache

def _cached(db: Session, site: str, source: str, key: str, refresh: bool, load, hours: float = CACHE_HOURS) -> dict:
    row = db.query(models.SeoPerformanceMetric).filter(models.SeoPerformanceMetric.site == site,
                                                       models.SeoPerformanceMetric.source == source,
                                                       models.SeoPerformanceMetric.key == key).first()
    fresh = row and row.fetched_at and (datetime.now(timezone.utc) - row.fetched_at.replace(tzinfo=row.fetched_at.tzinfo or timezone.utc)) < timedelta(hours=hours)
    if row is not None and fresh and not refresh:
        return {**(row.data or {}), "fetched_at": row.fetched_at.isoformat(), "cached": True}
    data = load()
    if row is None:
        row = models.SeoPerformanceMetric(site=site, source=source, key=key)
        db.add(row)
    row.data, row.fetched_at = data, datetime.now(timezone.utc)
    db.commit()
    return {**data, "fetched_at": row.fetched_at.isoformat(), "cached": False}


def _period(days: int) -> tuple:
    end = date.today() - timedelta(days=2)  # Search Console data lags ~2 days
    return (end - timedelta(days=days - 1)).isoformat(), end.isoformat()


def _path_of(url: str) -> str:
    from .seo_overview import _strip_locale
    from .seo_pages import normalise_path

    return _strip_locale(normalise_path(url))


# ─────────────────────────────────────────────────────────── Search Console

def gsc_report(db: Session, site: str, days: int = 28, refresh: bool = False) -> dict:
    st = status(site)["gsc"]
    if not st["connected"]:
        return {"connected": False, "reason": st["reason"] or status(site)["credentials"].get("reason")}
    start, end = _period(days)
    prop = st["property"]

    def load():
        url = f"https://searchconsole.googleapis.com/webmasters/v3/sites/{urllib.parse.quote(prop, safe='')}/searchAnalytics/query"
        headers = {"Authorization": f"Bearer {access_token()}"}
        pages = _post(url, {"startDate": start, "endDate": end, "dimensions": ["page"], "rowLimit": 1000}, headers)
        queries = _post(url, {"startDate": start, "endDate": end, "dimensions": ["page", "query"], "rowLimit": 5000}, headers)
        by_path: dict = {}
        for r in pages.get("rows") or []:
            p = _path_of(r["keys"][0])
            agg = by_path.setdefault(p, {"clicks": 0, "impressions": 0, "position_sum": 0.0, "queries": []})
            agg["clicks"] += r.get("clicks", 0)
            agg["impressions"] += r.get("impressions", 0)
            agg["position_sum"] += r.get("position", 0) * r.get("impressions", 0)
        for r in queries.get("rows") or []:
            p = _path_of(r["keys"][0])
            if p in by_path and len(by_path[p]["queries"]) < 10:
                by_path[p]["queries"].append({"query": r["keys"][1], "clicks": r.get("clicks", 0),
                                              "impressions": r.get("impressions", 0)})
        out, totals = {}, {"clicks": 0, "impressions": 0}
        for p, a in by_path.items():
            imp = a["impressions"] or 0
            out[p] = {"clicks": a["clicks"], "impressions": imp, "ctr": (a["clicks"] / imp) if imp else 0,
                      "position": (a["position_sum"] / imp) if imp else None, "queries": a["queries"]}
            totals["clicks"] += a["clicks"]
            totals["impressions"] += imp
        totals["ctr"] = totals["clicks"] / totals["impressions"] if totals["impressions"] else 0
        return {"connected": True, "property": prop, "start": start, "end": end, "totals": totals, "pages": out}

    try:
        return _cached(db, site, "gsc", f"{days}d", refresh, load)
    except AnalyticsError as exc:
        db.rollback()
        return {"connected": True, "error": str(exc)}


# ─────────────────────────────────────────────────────────── GA4

def _events(name: str, default: str) -> list:
    return [e.strip() for e in (_env(name) or default).split(",") if e.strip()]


def ga4_report(db: Session, site: str, days: int = 28, refresh: bool = False) -> dict:
    st = status(site)["ga4"]
    if not st["connected"]:
        return {"connected": False, "reason": st["reason"] or status(site)["credentials"].get("reason")}
    prop = st["property"]
    enquiry, booking = _events("GA4_ENQUIRY_EVENTS", "generate_lead"), _events("GA4_BOOKING_EVENTS", "purchase")

    def load():
        url = f"https://analyticsdata.googleapis.com/v1beta/properties/{urllib.parse.quote(prop)}:runReport"
        headers = {"Authorization": f"Bearer {access_token()}"}
        organic = {"filter": {"fieldName": "sessionDefaultChannelGroup", "stringFilter": {"value": "Organic Search"}}}
        rng = [{"startDate": f"{days}daysAgo", "endDate": "yesterday"}]
        sessions = _post(url, {"dateRanges": rng, "dimensions": [{"name": "landingPage"}], "metrics": [{"name": "sessions"}],
                               "dimensionFilter": organic, "limit": 1000}, headers)
        events = _post(url, {"dateRanges": rng, "dimensions": [{"name": "eventName"}, {"name": "landingPage"}],
                             "metrics": [{"name": "eventCount"}],
                             "dimensionFilter": {"andGroup": {"expressions": [organic, {"filter": {
                                 "fieldName": "eventName", "inListFilter": {"values": enquiry + booking}}}]}},
                             "limit": 5000}, headers)
        pages: dict = {}
        totals = {"organic_sessions": 0, "enquiries": 0, "bookings": 0}
        for r in sessions.get("rows") or []:
            p = _path_of(r["dimensionValues"][0]["value"] or "/")
            n = int(r["metricValues"][0]["value"] or 0)
            pages.setdefault(p, {"organic_sessions": 0, "enquiries": 0, "bookings": 0})["organic_sessions"] += n
            totals["organic_sessions"] += n
        for r in events.get("rows") or []:
            name, landing = r["dimensionValues"][0]["value"], _path_of(r["dimensionValues"][1]["value"] or "/")
            n = int(r["metricValues"][0]["value"] or 0)
            key = "enquiries" if name in enquiry else "bookings"
            pages.setdefault(landing, {"organic_sessions": 0, "enquiries": 0, "bookings": 0})[key] += n
            totals[key] += n
        return {"connected": True, "property": prop, "days": days, "events": {"enquiry": enquiry, "booking": booking},
                "totals": totals, "pages": pages}

    try:
        return _cached(db, site, "ga4", f"{days}d", refresh, load)
    except AnalyticsError as exc:
        db.rollback()
        return {"connected": True, "error": str(exc)}


# ─────────────────────────────────────────────────────────── PageSpeed

def pagespeed(db: Session, site: str, locale: str, path: str, url: str) -> dict:
    """Mobile Lighthouse performance (0–100) and Core Web Vitals of a public
    URL, stored for the score (key "<locale>:<path>")."""
    def load():
        params = {"url": url, "strategy": "mobile", "category": "performance"}
        if _env("PAGESPEED_API_KEY"):
            params["key"] = _env("PAGESPEED_API_KEY")
        api = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed?" + urllib.parse.urlencode(params)
        try:
            with urllib.request.urlopen(urllib.request.Request(api), timeout=90) as res:
                data = json.loads(res.read())
        except urllib.error.HTTPError as exc:
            raise AnalyticsError(f"PageSpeed answered {exc.code}: {exc.read()[:200].decode('utf-8', 'replace')}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise AnalyticsError(f"PageSpeed could not be reached: {exc}") from exc
        lh = data.get("lighthouseResult") or {}
        perf = ((lh.get("categories") or {}).get("performance") or {}).get("score")
        audits = lh.get("audits") or {}
        metric = lambda k: (audits.get(k) or {}).get("displayValue")  # noqa: E731
        field = (data.get("loadingExperience") or {}).get("overall_category")
        return {"url": url, "score": round(perf * 100) if perf is not None else None, "field": field,
                "lcp": metric("largest-contentful-paint"), "cls": metric("cumulative-layout-shift"),
                "tbt": metric("total-blocking-time")}

    return _cached(db, site, "psi", f"{locale}:{path}", True, load)

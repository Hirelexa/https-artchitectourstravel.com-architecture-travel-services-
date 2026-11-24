"""Admin: leads from the email-gated PDF downloads (client feedback 02/11 #8, #12).

Every "Download the catalogue / the program (PDF)" form on the Trips site saves
the visitor as a lead in trip.inquiries (source "Trips Portal PDF Download",
created by trip-service POST /api/v1/trip/leads/download) with the lead details
in ``extra_fields`` ({"lead": {kind, tripSlug, tripTitle, lang, privacyConsent,
consentAt, newsletter, emailSent, pdfUrl, pageUrl}}). This router lists them,
counts downloads per trip and exports CSV — behind the admin login.

GET /leads?kind=&trip=&q=&date_from=&date_to=&page=&limit=
GET /leads/stats
GET /leads/export.csv?<same filters>
"""
import csv
import io
import json
import re
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from ...db_config import get_db
from ...middleware.auth import get_current_user
from ...models import User

router = APIRouter()

LEAD_SOURCE = "Trips Portal PDF Download"
_LANG_CODE = {"english": "en", "spanish": "es", "french": "fr"}


def _rows(db: Session) -> list:
    try:
        res = db.execute(
            text(
                "SELECT id, created_at, email, first_name, last_name, inquiry_type, destination, "
                "language, subscribe_newsletter, extra_fields, message "
                "FROM trip.inquiries WHERE source = :src ORDER BY created_at DESC LIMIT 20000"
            ),
            {"src": LEAD_SOURCE},
        ).fetchall()
    except Exception:  # noqa: BLE001 — trip schema not present (e.g. local SQLite)
        db.rollback()
        return []
    out = []
    for r in res:
        extra = {}
        try:
            extra = (json.loads(r[9]) if r[9] else {}).get("lead") or {}
        except (ValueError, TypeError, AttributeError):
            extra = {}
        kind = extra.get("kind") or ("catalogue" if "catalogue" in str(r[5] or "").lower() else "programme")
        slug = extra.get("tripSlug")
        if not slug and r[10]:
            m = re.search(r"/trips/([a-z0-9-]+)", str(r[10]))
            slug = m.group(1) if m else None
        out.append({
            "id": str(r[0]),
            "createdAt": r[1].isoformat() if hasattr(r[1], "isoformat") else (str(r[1]) if r[1] else None),
            "email": r[2],
            "firstName": r[3] or "",
            "lastName": r[4] or "",
            "kind": kind,
            "tripSlug": slug if kind == "programme" else None,
            "tripTitle": (extra.get("tripTitle") or r[6]) if kind == "programme" else None,
            "language": extra.get("lang") or _LANG_CODE.get(str(r[7] or "").lower(), r[7]),
            "privacyConsent": bool(extra.get("privacyConsent")),
            "consentAt": extra.get("consentAt"),
            "newsletter": bool(r[8]),
            "emailSent": extra.get("emailSent"),
            "source": LEAD_SOURCE,
            "pageUrl": extra.get("pageUrl"),
            "pdfUrl": extra.get("pdfUrl"),
        })
    return out


def _filter(rows: list, kind, trip, q, date_from, date_to) -> list:
    if kind in ("catalogue", "programme"):
        rows = [r for r in rows if r["kind"] == kind]
    if trip:
        rows = [r for r in rows if r.get("tripSlug") == trip]
    if q:
        needle = q.strip().lower()
        rows = [r for r in rows if needle in f"{r['email']} {r['firstName']} {r['lastName']} {r.get('tripTitle') or ''}".lower()]
    if date_from:
        rows = [r for r in rows if (r["createdAt"] or "")[:10] >= date_from[:10]]
    if date_to:
        rows = [r for r in rows if (r["createdAt"] or "")[:10] <= date_to[:10]]
    return rows


@router.get("")
def list_leads(
    kind: Optional[str] = None,
    trip: Optional[str] = None,
    q: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    page: int = 1,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = _filter(_rows(db), kind, trip, q, date_from, date_to)
    page = max(1, page)
    limit = max(1, min(limit, 500))
    start = (page - 1) * limit
    return {"data": rows[start:start + limit], "meta": {"total": len(rows), "page": page, "limit": limit}}


@router.get("/stats")
def lead_stats(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    rows = _rows(db)
    by_trip: dict = {}
    for r in rows:
        if r["kind"] != "programme":
            continue
        key = r.get("tripSlug") or r.get("tripTitle") or "unknown"
        entry = by_trip.setdefault(key, {"tripSlug": r.get("tripSlug"), "tripTitle": r.get("tripTitle"), "count": 0, "last": None})
        entry["count"] += 1
        if not entry["last"] or (r["createdAt"] or "") > entry["last"]:
            entry["last"] = r["createdAt"]
    return {
        "total": len(rows),
        "byKind": {
            "catalogue": sum(1 for r in rows if r["kind"] == "catalogue"),
            "programme": sum(1 for r in rows if r["kind"] == "programme"),
        },
        "byTrip": sorted(by_trip.values(), key=lambda e: e["count"], reverse=True),
    }


@router.get("/export.csv")
def export_leads(
    kind: Optional[str] = None,
    trip: Optional[str] = None,
    q: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = _filter(_rows(db), kind, trip, q, date_from, date_to)
    buf = io.StringIO()
    cols = ["createdAt", "email", "firstName", "lastName", "kind", "tripTitle", "tripSlug", "language",
            "privacyConsent", "consentAt", "newsletter", "emailSent", "source", "pageUrl"]
    writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        writer.writerow(r)
    return Response(
        content="﻿" + buf.getvalue(),  # BOM so Excel opens UTF-8 correctly
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="artchitectours-leads.csv"'},
    )

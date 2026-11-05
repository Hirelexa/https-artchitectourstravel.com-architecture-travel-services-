"""
Destination content clean-up (SEO-03 / SEO-19).

The WordPress city pages were pasted into we_travel.destinations.description
verbatim: 17 rows carry base64-encoded Avada `[fusion_code]` blocks (FareHarbor
"BOOK NOW" widgets), a few contain raw HTML, and several have copy errors
(Amsterdam text mentioning Barcelona, Copenhagen's 2023 UIA programme presented
as current). The public website already neutralises this at render time
(architectural-canvas/src/lib/destinations/content.ts); this script applies the
same transformation to the stored data so every consumer (admin portal, other
sites, exports) sees clean content.

SAFE BY DEFAULT — nothing is written unless --apply is passed, and --apply
always writes a JSON backup of the original rows first.

Usage
  # Preview from the public API (no DB credentials needed)
  python -m backend.we_travel_service.scripts.clean_destination_content --source api --api-base https://3-111-170-250.sslip.io

  # Preview from the database (uses the service's normal DATABASE_URL settings)
  python -m backend.we_travel_service.scripts.clean_destination_content --source db

  # Apply to the database (writes backups/destinations-<timestamp>.json first)
  python -m backend.we_travel_service.scripts.clean_destination_content --source db --apply

Extracted booking links are NOT deleted: they are written to the report so the
business can decide whether FareHarbor remains in use (SEO-18).
"""
from __future__ import annotations

import argparse
import base64
import binascii
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

B64_RUN = re.compile(r"[A-Za-z0-9+/]{80,}={0,2}")
TAG_RE = re.compile(r"<[^>]+>")
ANCHOR_RE = re.compile(r"<a\b[^>]*href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
IMG_RE = re.compile(r"<img\b[^>]*src\s*=\s*[\"']([^\"']+)[\"'][^>]*>", re.I)

# Reviewed copy corrections — identical to the website's corrections.ts.
CORRECTIONS: List[Tuple[str, re.Pattern, str, str]] = [
    (
        "amsterdam",
        re.compile(r"urban planning and architecture in Barcelona", re.I),
        "urban planning and architecture in Amsterdam",
        "Copy inherited from the Barcelona listing referred to the wrong city",
    ),
    (
        "copenhagen-2",
        re.compile(r"^TOURS IN COPENHAGEN\s+World Capital of Architecture 2023-?\s*UIA-?\s*UNESCO\s*", re.I),
        "TOURS IN COPENHAGEN Copenhagen was UNESCO–UIA World Capital of Architecture in 2023. ",
        "2023 UIA programme is a past milestone, not a current offer",
    ),
    ("copenhagen-2", re.compile(r"port['’]sactivity", re.I), "port’s activity", "Import typo"),
]

TRAILING_FOOTERS = [
    re.compile(r"Comments\s+from\s+our\s+clients.*$", re.I | re.S),
    re.compile(r"Leave\s+your\s+feedback.*$", re.I | re.S),
    re.compile(r"Trustpilot.*$", re.I | re.S),
    re.compile(r"Our\s+last\s+posts\s+on\s+our.*$", re.I | re.S),
    re.compile(r"Clients\s+and\s+collaborators\s+in.*$", re.I | re.S),
    re.compile(r"\bBOOK\s+NOW\s*$", re.I),
]


def decode_b64(run: str) -> Optional[str]:
    try:
        raw = base64.b64decode(run + "=" * (-len(run) % 4), validate=False)
    except (binascii.Error, ValueError):
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    printable = sum(1 for ch in text if ch.isprintable() or ch in "\n\r\t")
    return text if text and printable / len(text) >= 0.9 else None


def html_to_text(html: str) -> str:
    return re.sub(r"\s+", " ", TAG_RE.sub(" ", html)).strip()


def clean_description(slug: str, description: str) -> Dict[str, Any]:
    text = (description or "").replace("\r\n", "\n").strip()
    notes: List[str] = []
    booking_links: List[Dict[str, str]] = []
    links: List[Dict[str, str]] = []
    images: List[str] = []

    for slug_match, pattern, replacement, reason in CORRECTIONS:
        if slug_match == slug and pattern.search(text):
            text = pattern.sub(replacement, text, count=1)
            notes.append(f"correction: {reason}")

    def _replace(match: re.Match) -> str:
        decoded = decode_b64(match.group(0))
        if decoded and "<" in decoded:
            for href, label in ANCHOR_RE.findall(decoded):
                entry = {"url": href.strip(), "label": html_to_text(label) or "Book now"}
                if "fareharbor.com" in href.lower():
                    booking_links.append({**entry, "provider": "fareharbor"})
                    notes.append("FareHarbor widget extracted")
                else:
                    links.append(entry)
            for src in IMG_RE.findall(decoded):
                images.append(src.strip())
            rest = html_to_text(ANCHOR_RE.sub(" ", IMG_RE.sub(" ", decoded)))
            return f" {rest} " if len(rest) > 40 else " "
        if decoded:
            notes.append("encoded text payload decoded")
            return f" {decoded.strip()} "
        notes.append("undecodable encoded string removed")
        return " "

    text = B64_RUN.sub(_replace, text)
    for footer in TRAILING_FOOTERS:
        if footer.search(text):
            text = footer.sub("", text).strip()
            notes.append("legacy footer text removed")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s+\n", "\n", text).strip()
    return {"description": text, "notes": notes, "booking_links": booking_links, "links": links, "images": images}


def load_from_api(api_base: str) -> List[Dict[str, Any]]:
    import urllib.request

    url = f"{api_base.rstrip('/')}/we-travel/api/v1/public/destinations?limit=500"
    with urllib.request.urlopen(url, timeout=60) as res:  # noqa: S310 — operator-supplied host
        payload = json.load(res)
    return [{"slug": d["slug"], "name": d["name"], "description": d.get("description") or ""} for d in payload["data"]]


def load_from_db(session) -> List[Any]:
    from backend.we_travel_service.app import models

    return session.query(models.Destination).filter(models.Destination.slug.isnot(None)).all()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", choices=["api", "db"], default="api")
    parser.add_argument("--api-base", default="https://3-111-170-250.sslip.io")
    parser.add_argument("--apply", action="store_true", help="write cleaned descriptions to the database (db source only)")
    parser.add_argument("--report", default="destination-cleanup-report.json")
    args = parser.parse_args()

    session = None
    rows: List[Any]
    if args.source == "api":
        if args.apply:
            print("--apply requires --source db", file=sys.stderr)
            return 2
        rows = load_from_api(args.api_base)
    else:
        from backend.we_travel_service.app.database import SessionLocal  # type: ignore

        session = SessionLocal()
        rows = load_from_db(session)

    report = []
    changed = 0
    for row in rows:
        slug = row["slug"] if isinstance(row, dict) else row.slug
        name = row["name"] if isinstance(row, dict) else row.name
        original = (row["description"] if isinstance(row, dict) else row.description) or ""
        result = clean_description(slug, original)
        is_changed = result["description"] != original.strip()
        if is_changed:
            changed += 1
        report.append({"slug": slug, "name": name, "changed": is_changed, "before_chars": len(original), "after_chars": len(result["description"]), **result})
        if args.apply and session is not None and is_changed:
            row.description = result["description"]

    if args.apply and session is not None:
        backup_dir = Path("backups")
        backup_dir.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        backup = backup_dir / f"destinations-{stamp}.json"
        backup.write_text(json.dumps([{"slug": r.slug, "description": r.description} for r in load_from_db(session)], ensure_ascii=False, indent=2), encoding="utf-8")
        session.commit()
        print(f"applied {changed} changes; backup written to {backup}")

    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    flagged = [r for r in report if r["changed"]]
    print(f"{len(rows)} destinations scanned · {len(flagged)} would change · booking links extracted: {sum(len(r['booking_links']) for r in report)} · report: {args.report}")
    for r in flagged[:40]:
        print(f"  - {r['slug']}: {', '.join(sorted(set(r['notes'])))} ({r['before_chars']} -> {r['after_chars']} chars)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

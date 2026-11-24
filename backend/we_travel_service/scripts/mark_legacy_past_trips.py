"""Mark the legacy WordPress trip editions that already took place as PAST.

Client feedback 02/11 #16 — trip types: Open (dated) · Past (dates passed) ·
Catalogue (no dates). These editions were imported from WordPress WITHOUT
their dates, so the backend's automatic rule (crud.trip_type_of) would read
them as Catalogue. Their real dates are noted below (from the old site).

Dry run by default. From the repo root:

    python backend/we_travel_service/scripts/mark_legacy_past_trips.py          # show changes
    python backend/we_travel_service/scripts/mark_legacy_past_trips.py --apply  # write (backs up first)

Only trips still in an open status (UPCOMING / ACTIVE / PUBLISHED) are touched.
A JSON backup of every changed row's previous status is written next to this
script before anything is committed.
"""
import json
import os
import sys
from datetime import datetime, timezone

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, REPO_ROOT)

LEGACY_PAST = {
    "architecture-trip-to-dubai-and-abu-dhabi": "14–20 Jan 2024",
    "architecture-trip-andalusia": "28 Dec 2024 – 5 Jan 2025",
    "trip-of-architecture-and-design-milan": "31 Oct – 3 Nov 2024",
    "venice-art-biennale-architecture-2024": "2024 season",
    "study-trip-to-copenhagen-2023": "3–8 Jul 2023",
    "workshop-for-architectours-in-venice-2023": "11–17 Sep 2023",
    "architecture-trip-to-oslo-norway": "18 Jun – 1 Jul 2024",
    "architectural-trip-to-seattle-and-vancouver": "1–9 Sep 2025",
    "architecture-trip-to-andalusia-an-architecture-of-the-senses": "28 Dec 2023 – 3 Jan 2024",
    "milan-salone-del-mobile": "22–26 Apr 2026",
    "venice-biennale-architecture-2025": "Sep 2025",
    "professional-architectural-trip-to-barcelona-uia-congress-special-architectural-tours": "ends 2 Jul 2026",
}


def main(apply: bool) -> int:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(REPO_ROOT, ".env"))
    from backend.we_travel_service.app import models
    from backend.we_travel_service.app.db_config import SessionLocal

    db = SessionLocal()
    try:
        rows = db.query(models.Trip).filter(models.Trip.slug.in_(list(LEGACY_PAST))).all()
        changes = []
        for trip in rows:
            status = str(getattr(trip.status, "value", trip.status or "")).lower()
            if status in ("upcoming", "active", "published"):
                changes.append((trip, status))
                print(f"  {trip.slug}: {status} -> past   ({LEGACY_PAST[trip.slug]})")
            else:
                print(f"  {trip.slug}: already {status or 'unset'} — unchanged")
        missing = sorted(set(LEGACY_PAST) - {t.slug for t in rows})
        for slug in missing:
            print(f"  {slug}: not found")
        if not changes:
            print("Nothing to change.")
            return 0
        if not apply:
            print(f"\nDry run: {len(changes)} trip(s) would be marked PAST. Re-run with --apply.")
            return 0
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = os.path.join(os.path.dirname(__file__), f"mark_legacy_past_trips.backup.{stamp}.json")
        with open(backup, "w", encoding="utf-8") as fh:
            json.dump([{"id": t.id, "slug": t.slug, "status": s} for t, s in changes], fh, indent=2)
        for trip, _ in changes:
            trip.status = models.TripStatus.PAST
        db.commit()
        print(f"\nMarked {len(changes)} trip(s) PAST. Backup: {backup}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv))

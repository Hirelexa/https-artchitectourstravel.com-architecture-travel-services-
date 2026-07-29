"""One-off backfill: stamp `tripType` onto Trip rows created before CreateTourPage
started setting it (see A-T-T/src/pages/CreateTourPage.jsx). Without a tripType,
_matches_site() in app/crud.py treats a trip as "both", so old tours leak into
the artchitectours-grid-journey (site=trip) /catalogue/trips listing.

Heuristic: the "Create Trip" wizard (useTripsStore.buildTripPayload) always
writes a full metadata object that includes the "about" key (even "" when
empty). CreateTourPage, before the fix, only ever wrote {"gallery": [...]} or
null. So: metadata containing "about" -> real trip ("trip"); anything else
with no tripType -> tour-page-created ("tour").

Rows that already have a non-empty tripType (including an explicit "both")
are left untouched — that's a deliberate admin choice, not a bug.

Usage:
    python -m backend.we_travel_service.backfill_tour_trip_type            # dry run, prints plan
    python -m backend.we_travel_service.backfill_tour_trip_type --apply    # writes changes
"""
import argparse
import json

from .app.db_config import SessionLocal
from .app.models import Trip


def _load_metadata(trip: Trip) -> dict:
    if not trip.trip_metadata:
        return {}
    try:
        return json.loads(trip.trip_metadata)
    except (ValueError, TypeError):
        return {}


def backfill(apply: bool) -> None:
    db = SessionLocal()
    try:
        trips = db.query(Trip).all()
        updates = {"trip": 0, "tour": 0}
        for trip in trips:
            metadata = _load_metadata(trip)
            existing = (metadata.get("tripType") or "").strip().lower()
            if existing:
                continue

            new_type = "trip" if "about" in metadata else "tour"
            updates[new_type] += 1
            print(f"  [{trip.id}] {trip.title!r} -> tripType={new_type!r}")

            if apply:
                metadata["tripType"] = new_type
                trip.trip_metadata = json.dumps(metadata)

        if apply:
            db.commit()
            print(f"\nApplied. Backfilled {updates['trip']} as 'trip', {updates['tour']} as 'tour'.")
        else:
            print(f"\nDry run. Would backfill {updates['trip']} as 'trip', {updates['tour']} as 'tour'.")
            print("Re-run with --apply to write changes.")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Write changes (default is dry run)")
    args = parser.parse_args()
    backfill(apply=args.apply)

"""One-off: generate the stored Spanish / French versions
(we_travel.trip_translations) for trips that already exist.

By default it processes only trips in a public state (already live on the sites);
pass --all to include drafts/archived too. Safe to re-run - it upserts each
language row. --skip-done skips trips already 'ready' in both languages.

    python backfill_trip_translations.py                 # 44 public trips
    python backfill_trip_translations.py --all           # every trip
    python backfill_trip_translations.py --skip-done      # resume a run
    python backfill_trip_translations.py --report out.json
"""
import argparse
import json
import time

from backend.we_travel_service.app.db_config import SessionLocal
from backend.we_travel_service.app import models
from backend.we_travel_service.app.utils.trip_translation import (
    regenerate_trip_translations, REQUIRED_LANGUAGES,
)

_NON_PUBLIC = {"draft", "daft", "archived", "cancelled", "deactivated"}


def _already_done(db, trip_id):
    rows = (
        db.query(models.TripTranslation.language, models.TripTranslation.status)
        .filter(models.TripTranslation.trip_id == trip_id)
        .all()
    )
    ok = {lang for lang, st in rows if st == "ready"}
    return all(lang in ok for lang in REQUIRED_LANGUAGES)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="include non-public trips")
    ap.add_argument("--limit", type=int, default=0, help="stop after N trips (0 = no limit)")
    ap.add_argument("--skip-done", action="store_true", help="skip trips already ready in both languages")
    ap.add_argument("--report", default="", help="write a JSON report to this path")
    args = ap.parse_args()

    db = SessionLocal()
    processed = ok_count = skipped = 0
    report = []
    t0 = time.time()
    try:
        trips = db.query(models.Trip).order_by(models.Trip.created_at.desc()).all()
        for trip in trips:
            status = getattr(trip.status, "value", str(trip.status or "")).strip().lower()
            if not args.all and status in _NON_PUBLIC:
                continue
            if args.skip_done and _already_done(db, trip.id):
                skipped += 1
                continue

            results = regenerate_trip_translations(db, trip)
            all_ok = all(results.values())
            if all_ok:
                trip.translations_ready = True
                db.commit()
                ok_count += 1
            else:
                trip.translations_ready = False
                db.commit()

            errs = {
                r.language: r.error
                for r in db.query(models.TripTranslation)
                .filter(models.TripTranslation.trip_id == trip.id).all()
                if r.status != "ready"
            }
            report.append({
                "id": trip.id, "slug": trip.slug, "title": trip.title,
                "status": status, "results": results, "errors": errs,
            })
            print(f"{'OK ' if all_ok else 'FAIL'}  {trip.id}  {(trip.title or '')[:38]:38}  {results}"
                  + (f"  {errs}" if errs else ""))

            processed += 1
            if args.limit and processed >= args.limit:
                break

        dt = time.time() - t0
        print(f"\nDone in {dt:.0f}s. processed={processed} fully_ok={ok_count} "
              f"failed={processed - ok_count} skipped={skipped}")
        if args.report:
            with open(args.report, "w", encoding="utf-8") as f:
                json.dump({"processed": processed, "ok": ok_count, "report": report}, f,
                          ensure_ascii=False, indent=2)
            print("report ->", args.report)
    finally:
        db.close()


if __name__ == "__main__":
    main()

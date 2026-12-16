"""SEO Management Phase 1 — data migration (see app/seo_pages.py).

The table we_travel.seo_pages is created at start-up (create_all) and the old
per-page SEO entries are imported once automatically. This script runs or
reverses those steps by hand:

    python backend/we_travel_service/scripts/seo_phase1.py --status
    python backend/we_travel_service/scripts/seo_phase1.py --import          # once (no-op if done)
    python backend/we_travel_service/scripts/seo_phase1.py --import --force  # again (never overwrites a row)
    python backend/we_travel_service/scripts/seo_phase1.py --rollback        # delete the imported rows + marker
    python backend/we_travel_service/scripts/seo_phase1.py --drop-table      # full revert (deletes admin edits too)

The old entries (Trips CMS page "seo", Tours city "seo" sections) are never
modified, so a rollback leaves the sites exactly as before Phase 1.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--status", action="store_true")
    group.add_argument("--import", dest="do_import", action="store_true")
    group.add_argument("--rollback", action="store_true")
    group.add_argument("--drop-table", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(REPO_ROOT))
    try:
        from dotenv import load_dotenv

        load_dotenv(REPO_ROOT / "backend" / ".env")
        load_dotenv(REPO_ROOT / ".env")
    except ImportError:
        pass
    from backend.we_travel_service.app import models, seo_pages  # noqa: E402
    from backend.we_travel_service.app.db_config import SessionLocal, engine  # noqa: E402

    if args.drop_table:
        models.SeoPage.__table__.drop(bind=engine, checkfirst=True)
        print("Dropped we_travel.seo_pages (it is created again at the next start-up).")
        return 0
    models.SeoPage.__table__.create(bind=engine, checkfirst=True)
    db = SessionLocal()
    try:
        if args.status:
            rows = db.query(models.SeoPage).count()
            legacy = db.query(models.SeoPage).filter(models.SeoPage.source == "legacy").count()
            print(f"seo_pages rows: {rows} (imported: {legacy}); import markers: {seo_pages._markers(db)}")
        elif args.do_import:
            print(seo_pages.import_legacy(db, force=args.force))
        elif args.rollback:
            print(f"Deleted {seo_pages.rollback_legacy(db)} imported rows.")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

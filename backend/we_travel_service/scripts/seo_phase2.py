"""SEO Management Phase 2 — data migration (landing pages, redirects, image texts).

At start-up (app/seo_pages.run_startup_import) the new tables seo_landing_pages,
seo_landing_locales and seo_redirects are created (create_all), the columns
alt / caption / title / texts_updated_at are added to media_assets, and the
Trips redirects of the CMS page "url-redirects" are copied once into
seo_redirects. This script runs or reverses those steps by hand:

    python backend/we_travel_service/scripts/seo_phase2.py --status
    python backend/we_travel_service/scripts/seo_phase2.py --import          # copy the CMS redirects (no-op if done)
    python backend/we_travel_service/scripts/seo_phase2.py --import --force  # again (never duplicates a source)
    python backend/we_travel_service/scripts/seo_phase2.py --rollback        # delete the copied redirects + marker
    python backend/we_travel_service/scripts/seo_phase2.py --drop --yes      # full revert: drop the 3 tables and the
                                                                             # media text columns (deletes admin edits)

The CMS redirect list is never modified (it stays the websites' fallback), so a
rollback leaves the sites redirecting exactly as before Phase 2.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
MEDIA_COLUMNS = ("alt", "caption", "title", "texts_updated_at")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--status", action="store_true")
    group.add_argument("--import", dest="do_import", action="store_true")
    group.add_argument("--rollback", action="store_true")
    group.add_argument("--drop", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--yes", action="store_true", help="confirm --drop")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(REPO_ROOT))
    try:
        from dotenv import load_dotenv

        load_dotenv(REPO_ROOT / "backend" / ".env")
        load_dotenv(REPO_ROOT / ".env")
    except ImportError:
        pass
    from sqlalchemy import text

    from backend.we_travel_service.app import models, seo_pages, seo_redirects  # noqa: E402
    from backend.we_travel_service.app.db_config import SessionLocal, engine  # noqa: E402

    tables = [models.SeoLandingLocale.__table__, models.SeoLandingPage.__table__, models.SeoRedirect.__table__]
    if args.drop:
        if not args.yes:
            print("--drop deletes every landing page, redirect and image text typed in Admin → SEO. Add --yes to confirm.")
            return 1
        for t in tables:
            t.drop(bind=engine, checkfirst=True)
        with engine.begin() as conn:
            for col in MEDIA_COLUMNS:
                conn.execute(text(f"ALTER TABLE we_travel.media_assets DROP COLUMN IF EXISTS {col}"))
        db = SessionLocal()
        try:
            markers = seo_pages._markers(db)
            markers.pop(seo_redirects.IMPORT_MARKER, None)
            seo_pages._set_markers(db, markers)
            db.commit()
        finally:
            db.close()
        print("Dropped the Phase 2 tables and media text columns (created again at the next start-up).")
        return 0
    for t in reversed(tables):
        t.create(bind=engine, checkfirst=True)
    with engine.begin() as conn:
        for stmt in seo_pages.PHASE2_DDL:
            conn.execute(text(stmt))
    db = SessionLocal()
    try:
        if args.status:
            imported = db.query(models.SeoRedirect).filter(models.SeoRedirect.reason == "import").count()
            print(f"landing pages: {db.query(models.SeoLandingPage).count()} · language versions: "
                  f"{db.query(models.SeoLandingLocale).count()} · redirects: {db.query(models.SeoRedirect).count()} "
                  f"(copied from the CMS: {imported}) · marker: {seo_pages._markers(db).get(seo_redirects.IMPORT_MARKER)}")
        elif args.do_import:
            print(seo_redirects.import_cms_redirects(db, force=args.force))
        elif args.rollback:
            n = db.query(models.SeoRedirect).filter(models.SeoRedirect.reason == "import").delete(synchronize_session=False)
            markers = seo_pages._markers(db)
            markers.pop(seo_redirects.IMPORT_MARKER, None)
            seo_pages._set_markers(db, markers)
            db.commit()
            print(f"Deleted {n} copied redirects.")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""SEO Management Phases 4–6 — data migration (roles, versions, audit log, metrics).

At start-up the tables seo_roles, seo_user_roles, seo_landing_versions,
seo_audit_logs and seo_performance_metrics are created (create_all), the
workflow columns are added to seo_landing_pages (PHASE5_DDL) and the four roles
of the spec are seeded (never overwriting edits). Nothing existing is changed.

    python backend/we_travel_service/scripts/seo_phase456.py --status
    python backend/we_travel_service/scripts/seo_phase456.py --seed-roles
    python backend/we_travel_service/scripts/seo_phase456.py --drop --yes   # full revert (roles, history, metrics)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
COLUMNS = ("submitted_by", "submitted_at", "approved_by", "approved_at", "review_comment")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--status", action="store_true")
    group.add_argument("--seed-roles", action="store_true")
    group.add_argument("--drop", action="store_true")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(REPO_ROOT))
    try:
        from dotenv import load_dotenv

        load_dotenv(REPO_ROOT / "backend" / ".env")
        load_dotenv(REPO_ROOT / ".env")
    except ImportError:
        pass
    from sqlalchemy import text

    from backend.we_travel_service.app import models, seo_access  # noqa: E402
    from backend.we_travel_service.app.db_config import SessionLocal, engine  # noqa: E402

    tables = [models.SeoUserRole.__table__, models.SeoRole.__table__, models.SeoLandingVersion.__table__,
              models.SeoAuditLog.__table__, models.SeoPerformanceMetric.__table__]
    if args.drop:
        if not args.yes:
            print("--drop deletes the SEO roles, version history, audit log and analytics cache. Add --yes to confirm.")
            return 1
        for t in tables:
            t.drop(bind=engine, checkfirst=True)
        with engine.begin() as conn:
            for col in COLUMNS:
                conn.execute(text(f"ALTER TABLE we_travel.seo_landing_pages DROP COLUMN IF EXISTS {col}"))
        print("Dropped (created again at the next start-up; staff users then have no SEO role until given one).")
        return 0
    for t in reversed(tables):
        t.create(bind=engine, checkfirst=True)
    db = SessionLocal()
    try:
        if args.seed_roles:
            print(f"Added {seo_access.seed_roles(db)} role(s).")
        else:
            print(f"roles: {db.query(models.SeoRole).count()} · users with a role: {db.query(models.SeoUserRole).count()} · "
                  f"versions: {db.query(models.SeoLandingVersion).count()} · audit entries: {db.query(models.SeoAuditLog).count()}")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""SEO Management Phase 3 — landing page content blocks (app/seo_blocks.py).

At start-up (app/seo_pages.run_startup_import) the JSON columns ``blocks`` are
added to seo_landing_pages (the ordered block list; NULL = the default list)
and seo_landing_locales (the block texts of each language). No data is
migrated: existing landing pages keep working with the default list.

    python backend/we_travel_service/scripts/seo_phase3.py --status
    python backend/we_travel_service/scripts/seo_phase3.py --reset-blocks --yes   # every page back to the default list
    python backend/we_travel_service/scripts/seo_phase3.py --drop --yes           # full revert: drop both columns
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
    group.add_argument("--reset-blocks", action="store_true")
    group.add_argument("--drop", action="store_true")
    parser.add_argument("--yes", action="store_true", help="confirm --reset-blocks / --drop")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(REPO_ROOT))
    try:
        from dotenv import load_dotenv

        load_dotenv(REPO_ROOT / "backend" / ".env")
        load_dotenv(REPO_ROOT / ".env")
    except ImportError:
        pass
    from sqlalchemy import text

    from backend.we_travel_service.app import seo_pages  # noqa: E402
    from backend.we_travel_service.app.db_config import engine  # noqa: E402

    if (args.reset_blocks or args.drop) and not args.yes:
        print("This deletes the block lists and block texts typed in Admin → SEO. Add --yes to confirm.")
        return 1
    with engine.begin() as conn:
        if args.drop:
            for table in ("seo_landing_pages", "seo_landing_locales"):
                conn.execute(text(f"ALTER TABLE we_travel.{table} DROP COLUMN IF EXISTS blocks"))
            print("Dropped the blocks columns (added again at the next start-up).")
            return 0
        for stmt in seo_pages.PHASE3_DDL:
            conn.execute(text(stmt))
        if args.reset_blocks:
            conn.execute(text("UPDATE we_travel.seo_landing_pages SET blocks = NULL"))
            conn.execute(text("UPDATE we_travel.seo_landing_locales SET blocks = NULL"))
            print("Every landing page uses the default block list again.")
            return 0
        own = conn.execute(text("SELECT count(*) FROM we_travel.seo_landing_pages WHERE blocks IS NOT NULL")).scalar()
        total = conn.execute(text("SELECT count(*) FROM we_travel.seo_landing_pages")).scalar()
        print(f"landing pages: {total} · with their own block list: {own}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

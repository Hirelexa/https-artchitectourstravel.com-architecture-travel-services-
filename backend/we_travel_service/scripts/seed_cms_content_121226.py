"""QA 12/12 batch 2 — Trips CMS content seed (see app/cms_seed_121226.py).

Runs automatically once at backend start-up (main.py). Use this script to
preview it, or to run it again after an admin emptied fields on purpose:

    # what it would change (nothing is written)
    python backend/we_travel_service/scripts/seed_cms_content_121226.py --dry-run
    # apply (only if the start-up run has not happened yet)
    python backend/we_travel_service/scripts/seed_cms_content_121226.py
    # apply again even though it already ran (still only fills EMPTY fields)
    python backend/we_travel_service/scripts/seed_cms_content_121226.py --force

Bundled pictures are uploaded to Cloudinary, or to the local uploads folder
under PUBLIC_BASE_URL; pass --public-base-url https://<api host> when neither
is set in the environment (else picture fields stay empty and the website keeps
its built-in pictures).

On the EC2 server (docker compose):
    docker compose exec <backend service> python backend/we_travel_service/scripts/seed_cms_content_121226.py --dry-run
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
REPO_ROOT = HERE.parents[3]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="show what would change, write nothing")
    parser.add_argument("--force", action="store_true", help="run even if the seed already ran")
    parser.add_argument("--public-base-url", default=None, help="public origin of the API for uploaded pictures")
    parser.add_argument("--verbose", action="store_true", help="list every field filled")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(REPO_ROOT))
    try:
        from dotenv import load_dotenv

        load_dotenv(REPO_ROOT / "backend" / ".env")
        load_dotenv(REPO_ROOT / ".env")
    except ImportError:
        pass
    from backend.we_travel_service.app.cms_seed_121226 import run_cms_seed_121226  # noqa: E402

    stats = run_cms_seed_121226(dry_run=args.dry_run, force=args.force, public_base_url=args.public_base_url)
    log = stats.pop("log")
    print(json.dumps(stats, indent=2, ensure_ascii=False))
    if args.verbose or args.dry_run:
        for line in log:
            print("  ", line)
    if stats["skipped"]:
        print("Already applied (site_settings key cms_seed_runs). Use --force to run it again.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

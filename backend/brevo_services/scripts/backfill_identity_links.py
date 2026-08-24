"""One-off, explicitly-run backfill (plan Step 17 / §8 Migration Strategy).

Matches existing brevo.contacts rows to we_travel.contacts by email and
populates the we_travel_contact_id link added in Step 1 — for contacts that
existed before identity.py started setting this link automatically on every
new write. Idempotent (safe to re-run: only touches rows where the link is
still NULL) and non-destructive (only ever sets a column, never deletes or
overwrites an existing link).

Usage:
    python -m backend.brevo_services.scripts.backfill_identity_links [--dry-run]

Not run automatically anywhere (not in ensure_schema, not on app startup) —
this touches potentially many rows and should be run deliberately, once,
by whoever is doing the migration, with its output reviewed.
"""
import argparse
import sys

from sqlalchemy import text

from backend.brevo_services.app.db_config import SessionLocal


def run(dry_run: bool = False) -> None:
    db = SessionLocal()
    try:
        candidates = db.execute(text(
            "SELECT id, email FROM brevo.contacts WHERE we_travel_contact_id IS NULL"
        )).fetchall()

        if not candidates:
            print("No brevo.contacts rows need backfilling — nothing to do.")
            return

        print(f"Found {len(candidates)} brevo.contacts row(s) with no we_travel_contact_id link.")

        matched = 0
        for brevo_id, email in candidates:
            we_travel_row = db.execute(
                text("SELECT id FROM we_travel.contacts WHERE email = :email"), {"email": email}
            ).fetchone()
            if not we_travel_row:
                continue
            matched += 1
            print(f"  {email}: brevo.contacts.{brevo_id} -> we_travel.contacts.{we_travel_row[0]}")
            if not dry_run:
                db.execute(
                    text("UPDATE brevo.contacts SET we_travel_contact_id = :wt_id WHERE id = :id"),
                    {"wt_id": we_travel_row[0], "id": brevo_id},
                )

        if dry_run:
            print(f"\nDry run: would link {matched}/{len(candidates)} contact(s). Re-run without --dry-run to apply.")
        else:
            db.commit()
            print(f"\nLinked {matched}/{len(candidates)} contact(s). "
                  f"{len(candidates) - matched} had no matching we_travel.contacts row (left unlinked, not an error).")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Report what would change without writing anything.")
    args = parser.parse_args()
    run(dry_run=args.dry_run)
    sys.exit(0)

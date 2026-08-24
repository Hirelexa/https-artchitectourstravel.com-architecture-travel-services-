"""One-off, explicitly-run seed-data review/cleanup (plan Step 17 / §8 / §25
Migration Strategy).

backend/brevo_services/seed.py's seed_db() (dev/demo bootstrap) creates
recognizable sample rows: 12 contacts under @example.com, a "Welcome Series"
campaign plus 10 "Automation Blast #N" campaigns, one "New & Subscribed"
segment, one "Welcome Series Automation" automation, and their supporting
folder/list ("Newsletter Subscribers" / "General Updates"). This script finds
exactly those rows by those markers — nothing else — and:

  - by default, only LISTS what it found (no writes at all)
  - with --confirm, deletes them

Never run automatically (not in ensure_schema, not on app startup, not
anywhere in the request path) — per the project's rule against silently
destroying data, this requires a human to explicitly invoke it after
reviewing the listing. Real production contacts/campaigns are never touched:
the markers above (the @example.com domain, the specific seeded names) don't
match anything a real inquiry/newsletter/campaign flow would ever produce.

Usage:
    python -m backend.brevo_services.scripts.cleanup_seed_data            # list only
    python -m backend.brevo_services.scripts.cleanup_seed_data --confirm  # delete
"""
import argparse
import sys

from backend.brevo_services.app.db_config import SessionLocal
from backend.brevo_services.app import models

SEED_CAMPAIGN_NAMES = ["Welcome Series"] + [f"Automation Blast #{i + 1}" for i in range(10)]
SEED_SEGMENT_NAME = "New & Subscribed"
SEED_AUTOMATION_NAME = "Welcome Series Automation"
SEED_FOLDER_NAME = "Newsletter Subscribers"
SEED_LIST_NAME = "General Updates"


def find_seed_rows(db):
    contacts = db.query(models.Contact).filter(models.Contact.email.ilike("%@example.com")).all()
    campaigns = db.query(models.Campaign).filter(models.Campaign.name.in_(SEED_CAMPAIGN_NAMES)).all()
    segments = db.query(models.Segment).filter(models.Segment.name == SEED_SEGMENT_NAME).all()
    automations = db.query(models.Automation).filter(models.Automation.name == SEED_AUTOMATION_NAME).all()
    folders = db.query(models.ContactFolder).filter(models.ContactFolder.name == SEED_FOLDER_NAME).all()
    lists = db.query(models.ContactList).filter(models.ContactList.name == SEED_LIST_NAME).all()
    return contacts, campaigns, segments, automations, folders, lists


def run(confirm: bool = False) -> None:
    db = SessionLocal()
    try:
        contacts, campaigns, segments, automations, folders, lists = find_seed_rows(db)

        print("Seed data found:")
        print(f"  Contacts (@example.com): {len(contacts)}")
        for c in contacts:
            print(f"    - {c.email} ({c.id})")
        print(f"  Campaigns: {len(campaigns)}")
        for c in campaigns:
            print(f"    - {c.name} ({c.id})")
        print(f"  Segments: {len(segments)}")
        for s in segments:
            print(f"    - {s.name} ({s.id})")
        print(f"  Automations: {len(automations)}")
        for a in automations:
            print(f"    - {a.name} ({a.id})")
        print(f"  Folders: {len(folders)}")
        print(f"  Lists: {len(lists)}")

        total = len(contacts) + len(campaigns) + len(segments) + len(automations) + len(folders) + len(lists)
        if total == 0:
            print("\nNo seed data found — nothing to clean up.")
            return

        if not confirm:
            print(f"\n{total} row(s) matched. This was a listing only — re-run with --confirm to delete them.")
            return

        # Order matters: contacts/campaigns/segments/automations first (their
        # own cascades handle child rows — CampaignSend, AutomationMessage,
        # AutomationLog, ListMembership, etc.), then the now-empty folder/list.
        for c in contacts:
            db.delete(c)
        for c in campaigns:
            db.delete(c)
        for s in segments:
            db.delete(s)
        for a in automations:
            db.delete(a)
        db.commit()
        for l in lists:
            db.delete(l)
        for f in folders:
            db.delete(f)
        db.commit()
        print(f"\nDeleted {total} seed row(s).")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", action="store_true", help="Actually delete — omit to only list what would be deleted.")
    args = parser.parse_args()
    run(confirm=args.confirm)
    sys.exit(0)

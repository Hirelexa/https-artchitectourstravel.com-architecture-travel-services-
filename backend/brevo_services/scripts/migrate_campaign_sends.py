"""One-off, explicitly-run copy of historical CampaignSend rows into
CampaignRecipient (plan §8 Migration Strategy / Step 19).

As of Step 8, campaign sending writes CampaignRecipient rows, not
CampaignSend — but CampaignSend still holds real history from before that
change (and from seed.py's demo data). This script copies each CampaignSend
row into the equivalent CampaignRecipient row (idempotent — skips a
campaign/contact pair that's already been copied) so the recipient-queue
view and analytics endpoints see the full history in one place. It does NOT
delete anything from campaign_sends — CampaignSend stays as-is; dropping it
is a separate, later decision, not made here.

Usage:
    python -m backend.brevo_services.scripts.migrate_campaign_sends [--dry-run]
"""
import argparse
import sys
import uuid

from backend.brevo_services.app.db_config import SessionLocal
from backend.brevo_services.app import models


def run(dry_run: bool = False) -> None:
    db = SessionLocal()
    try:
        legacy_rows = db.query(models.CampaignSend).all()
        if not legacy_rows:
            print("No CampaignSend rows found — nothing to migrate.")
            return

        existing_pairs = {
            (r.campaign_id, r.contact_id)
            for r in db.query(models.CampaignRecipient.campaign_id, models.CampaignRecipient.contact_id).all()
        }

        state_map = {
            models.CampaignSendStatus.SENT: models.CampaignRecipientState.SENT,
            models.CampaignSendStatus.FAILED: models.CampaignRecipientState.FAILED,
        }

        copied = 0
        for row in legacy_rows:
            key = (row.campaign_id, row.contact_id)
            if key in existing_pairs:
                continue
            state = state_map.get(row.status, models.CampaignRecipientState.SENT)
            if row.clicked_at:
                state = models.CampaignRecipientState.CLICKED
            elif row.opened_at:
                state = models.CampaignRecipientState.OPENED

            print(f"  campaign={row.campaign_id} contact={row.contact_id} -> {state.value}")
            if not dry_run:
                db.add(models.CampaignRecipient(
                    id=str(uuid.uuid4()),
                    campaign_id=row.campaign_id,
                    contact_id=row.contact_id,
                    state=state,
                    queued_at=row.sent_at,
                    sent_at=row.sent_at,
                    opened_at=row.opened_at,
                    clicked_at=row.clicked_at,
                ))
            existing_pairs.add(key)
            copied += 1

        if dry_run:
            print(f"\nDry run: would copy {copied}/{len(legacy_rows)} row(s). Re-run without --dry-run to apply.")
        else:
            db.commit()
            print(f"\nCopied {copied}/{len(legacy_rows)} row(s) "
                  f"({len(legacy_rows) - copied} already existed in campaign_recipients).")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Report what would be copied without writing anything.")
    args = parser.parse_args()
    run(dry_run=args.dry_run)
    sys.exit(0)

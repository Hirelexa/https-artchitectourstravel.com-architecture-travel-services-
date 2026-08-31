"""Real, application-owned email open/click tracking (plan §6 / Step 9).
Both endpoints are deliberately public/unauthenticated — a recipient's mail
client or browser hits these with no session — security comes from the
signed, single-purpose token in the URL, not from a login check. Never
applied to transactional email (see tracking_tokens.instrument_email_html's
docstring)."""
import base64
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import models, automation_bus
from ...tracking_tokens import read_click_token, read_open_token

router = APIRouter()

# A standard 1x1 transparent GIF — returned unconditionally (even for an
# invalid/expired token) so a broken tracking pixel never shows as a visibly
# broken image in the recipient's mail client.
_TRANSPARENT_GIF = base64.b64decode(
    "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBTAA7"
)


@router.get("/open/{token}")
def track_open(token: str, db: Session = Depends(get_db)):
    recipient_id = read_open_token(token)
    if recipient_id:
        recipient = db.query(models.CampaignRecipient).filter(models.CampaignRecipient.id == recipient_id).first()
        if recipient and recipient.opened_at is None:
            recipient.opened_at = datetime.now(timezone.utc)
            if recipient.state in (models.CampaignRecipientState.SENT, models.CampaignRecipientState.DELIVERED):
                recipient.state = models.CampaignRecipientState.OPENED
            campaign = db.query(models.Campaign).filter(models.Campaign.id == recipient.campaign_id).first()
            if campaign:
                campaign.open_count = (campaign.open_count or 0) + 1
            db.add(models.ContactActivity(
                contact_id=recipient.contact_id, event_type="campaign_opened",
                detail={"campaign_id": recipient.campaign_id},
            ))
            db.commit()
            automation_bus.emit(db, models.AutomationTriggerType.CAMPAIGN_OPENED, recipient.contact_id)
            automation_bus.emit(db, models.AutomationTriggerType.EMAIL_OPENED, recipient.contact_id)
    return Response(content=_TRANSPARENT_GIF, media_type="image/gif", headers={"Cache-Control": "no-store"})


@router.get("/click/{token}")
def track_click(token: str, db: Session = Depends(get_db)):
    parsed = read_click_token(token)
    if not parsed or not parsed[1]:
        raise HTTPException(status_code=404, detail="Invalid tracking link")
    recipient_id, url = parsed

    recipient = db.query(models.CampaignRecipient).filter(models.CampaignRecipient.id == recipient_id).first()
    if recipient:
        now = datetime.now(timezone.utc)
        if recipient.opened_at is None:
            recipient.opened_at = now  # a click implies an open, even if the pixel never loaded
        if recipient.clicked_at is None:
            recipient.clicked_at = now
            recipient.state = models.CampaignRecipientState.CLICKED
            campaign = db.query(models.Campaign).filter(models.Campaign.id == recipient.campaign_id).first()
            if campaign:
                campaign.click_count = (campaign.click_count or 0) + 1
            db.add(models.ContactActivity(
                contact_id=recipient.contact_id, event_type="campaign_clicked",
                detail={"campaign_id": recipient.campaign_id, "url": url},
            ))
            db.commit()
            automation_bus.emit(db, models.AutomationTriggerType.CAMPAIGN_CLICKED, recipient.contact_id)
            automation_bus.emit(db, models.AutomationTriggerType.LINK_CLICKED, recipient.contact_id)
        else:
            db.commit()

    return RedirectResponse(url=url, status_code=302)

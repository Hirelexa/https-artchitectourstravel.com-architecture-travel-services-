import uuid

from app import models
from app.tracking_tokens import make_click_token, make_open_token


def _campaign_recipient(db):
    contact = models.Contact(email=f"track.{uuid.uuid4().hex[:8]}@example-test.invalid")
    db.add(contact)
    db.flush()
    campaign = models.Campaign(name="Tracking test", subject="Hi", content="<p>x</p>")
    db.add(campaign)
    db.flush()
    recipient = models.CampaignRecipient(campaign_id=campaign.id, contact_id=contact.id, state=models.CampaignRecipientState.SENT)
    db.add(recipient)
    db.commit()
    return recipient, campaign


def test_open_pixel_records_open_and_returns_gif(client, db):
    recipient, campaign = _campaign_recipient(db)
    token = make_open_token(recipient.id)

    r = client.get(f"/api/v1/tracking/open/{token}")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/gif"

    db.refresh(recipient)
    assert recipient.opened_at is not None
    db.refresh(campaign)
    assert campaign.open_count == 1


def test_open_pixel_invalid_token_still_returns_gif(client):
    """A broken/expired token must never surface as a visibly broken image."""
    r = client.get("/api/v1/tracking/open/not-a-real-token")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/gif"


def test_click_redirects_and_records_click(client, db):
    recipient, campaign = _campaign_recipient(db)
    token = make_click_token(recipient.id, "https://example.com/destination")

    r = client.get(f"/api/v1/tracking/click/{token}", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "https://example.com/destination"

    db.refresh(recipient)
    assert recipient.clicked_at is not None
    assert recipient.opened_at is not None  # a click implies an open
    db.refresh(campaign)
    assert campaign.click_count == 1


def test_click_invalid_token_rejected(client):
    r = client.get("/api/v1/tracking/click/not-a-real-token", follow_redirects=False)
    assert r.status_code == 404

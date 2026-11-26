from datetime import datetime, timedelta, timezone

from .app.db_config import SessionLocal
from .app.models import (
    ContactFolder, ContactList, Contact, ContactStatus, ListMembership,
    CampaignSend, CampaignSendStatus, Segment, SegmentCategory,
    Template, Campaign, CampaignStatus,
    Automation, AutomationMessage, AutomationStatus, AutomationTriggerType,
    TransactionalTemplate, TransactionalEmailLog, TransactionalSMSLog, TransactionalStatus,
)

FOLDER_NAME = "Newsletter Subscribers"
LIST_NAME = "General Updates"

# (email, first_name, last_name, days_ago_created, status)
SAMPLE_CONTACTS = [
    ("ava.thompson@example.com", "Ava", "Thompson", 3, ContactStatus.SUBSCRIBED),
    ("liam.rodriguez@example.com", "Liam", "Rodriguez", 8, ContactStatus.SUBSCRIBED),
    ("sofia.kim@example.com", "Sofia", "Kim", 15, ContactStatus.SUBSCRIBED),
    ("noah.patel@example.com", "Noah", "Patel", 22, ContactStatus.SUBSCRIBED),
    ("mia.johnson@example.com", "Mia", "Johnson", 28, ContactStatus.SUBSCRIBED),
    ("ethan.garcia@example.com", "Ethan", "Garcia", 45, ContactStatus.SUBSCRIBED),
    ("olivia.chen@example.com", "Olivia", "Chen", 60, ContactStatus.SUBSCRIBED),
    ("lucas.martin@example.com", "Lucas", "Martin", 75, ContactStatus.SUBSCRIBED),
    ("emma.davis@example.com", "Emma", "Davis", 90, ContactStatus.SUBSCRIBED),
    ("james.wilson@example.com", "James", "Wilson", 120, ContactStatus.SUBSCRIBED),
    ("charlotte.moore@example.com", "Charlotte", "Moore", 40, ContactStatus.UNSUBSCRIBED),
    ("benjamin.taylor@example.com", "Benjamin", "Taylor", 100, ContactStatus.UNSUBSCRIBED),
]

PREDEFINED_TEMPLATES = [
    {
        "name": "Welcome Email",
        "subject": "Welcome aboard, {{first_name}}!",
        "content": "<h2>Welcome, {{first_name}}!</h2><p>We're thrilled to have you with us. Explore what we've got in store for you.</p>",
    },
    {
        "name": "Monthly Newsletter",
        "subject": "Your monthly update from Artchitectours",
        "content": "<h2>Hi {{first_name}},</h2><p>Here's what's new this month. Stay tuned for more updates!</p>",
    },
    {
        "name": "Promotional Offer",
        "subject": "A special offer just for you, {{first_name}}",
        "content": "<h2>Limited-time offer!</h2><p>Hi {{first_name}}, enjoy an exclusive deal available only this week.</p>",
    },
    {
        "name": "Event Invitation",
        "subject": "You're invited, {{first_name}}!",
        "content": "<h2>You're invited!</h2><p>Hi {{first_name}}, join us for our upcoming event — we'd love to see you there.</p>",
    },
]

# Transactional-purpose predefined templates, looked up by name at send time by
# tours_service/trip-service (inquiry confirmation, newsletter welcome) and by
# the admin reply UI (reply acknowledgement) — kept separate from the
# marketing PREDEFINED_TEMPLATES above so their names are a stable contract.
TRANSACTIONAL_PREDEFINED_TEMPLATES = [
    {
        "name": "Inquiry Confirmation",
        "subject": "We've received your inquiry, {{first_name}} | Artchitectours",
        "content": (
            "<h2>Thank you for contacting Artchitectours, {{first_name}}!</h2>"
            "<p>We've received your inquiry and a member of the Artchitectours team will get back to you shortly.</p>"
            "<p><strong>Your message:</strong> {{message}}</p>"
            "<p>The Artchitectours Team</p>"
        ),
    },
    {
        "name": "Newsletter Welcome",
        "subject": "You're subscribed, {{first_name}}!",
        "content": (
            "<h2>Welcome to our newsletter, {{first_name}}!</h2>"
            "<p>You'll now receive our latest updates, offers, and travel inspiration straight to your inbox.</p>"
        ),
    },
    # Email-gated downloads on the trips website (trip-service
    # POST /api/v1/trip/leads/download). Placeholders: {{first_name}},
    # {{trip_title}}, {{download_url}}.
    {
        "name": "Catalogue Download",
        "subject": "Your Artchitectours trips catalogue",
        "content": '<div style="background:#F3F4F1; padding: 24px 12px; font-family: Arial, Helvetica, sans-serif;">\n<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px; margin:0 auto; background:#fff; border:1px solid #1F2937;">\n<tr><td style="background:#1F2937; padding: 18px 24px;">\n<span style="color:#fff; font-size:1rem; font-weight:800; letter-spacing:0.05em;">ARTCHITECTOURS</span>\n</td></tr>\n<tr><td style="padding: 32px 24px;">\n<div style="font-size:1.4rem; font-weight:800; color:#1F2937; margin-bottom:12px; text-transform:uppercase;">Here is our trips catalogue, {{first_name}}</div>\n<p style="margin: 0 0 24px; line-height: 1.6; color: #4B5563; font-size:0.95rem;">Thank you for your interest in our architecture trips. Inside you will find every itinerary we offer — all of them can be adapted to your group, dates and budget.</p>\n<a href="{{download_url}}" style="display:inline-block; background:#f05d3b; color:#1F2937; font-weight:800; text-decoration:none; text-transform:uppercase; letter-spacing:0.1em; font-size:0.85rem; padding:14px 22px; border:1px solid #1F2937;">Download the catalogue &rarr;</a>\n<p style="margin: 24px 0 0; line-height: 1.6; color: #4B5563; font-size:0.85rem;">\nQuestions or want a tailor-made version? Just reply to this email or write to info@artchitectours.com.\n</p>\n</td></tr>\n<tr><td style="background:#1F2937; padding: 20px 24px;">\n<p style="margin:0 0 8px; font-size:0.72rem; color:#9CA3AF; line-height:1.6;">You received this email because you requested this document on our website.</p>\n<p style="margin:0; font-size:0.72rem; color:#6B7280;">Artchitectours · Barcelona, Spain</p>\n</td></tr>\n</table>\n</div>',
    },
    {
        "name": "Programme Download",
        "subject": "Programme: {{trip_title}}",
        "content": '<div style="background:#F3F4F1; padding: 24px 12px; font-family: Arial, Helvetica, sans-serif;">\n<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px; margin:0 auto; background:#fff; border:1px solid #1F2937;">\n<tr><td style="background:#1F2937; padding: 18px 24px;">\n<span style="color:#fff; font-size:1rem; font-weight:800; letter-spacing:0.05em;">ARTCHITECTOURS</span>\n</td></tr>\n<tr><td style="padding: 32px 24px;">\n<div style="font-size:1.4rem; font-weight:800; color:#1F2937; margin-bottom:12px; text-transform:uppercase;">The programme of {{trip_title}}</div>\n<p style="margin: 0 0 24px; line-height: 1.6; color: #4B5563; font-size:0.95rem;">Hi {{first_name}}, here is the full day-by-day programme of this trip, with the visits, hotels and practical information.</p>\n<a href="{{download_url}}" style="display:inline-block; background:#f05d3b; color:#1F2937; font-weight:800; text-decoration:none; text-transform:uppercase; letter-spacing:0.1em; font-size:0.85rem; padding:14px 22px; border:1px solid #1F2937;">Download the programme &rarr;</a>\n<p style="margin: 24px 0 0; line-height: 1.6; color: #4B5563; font-size:0.85rem;">\nQuestions or want a tailor-made version? Just reply to this email or write to info@artchitectours.com.\n</p>\n</td></tr>\n<tr><td style="background:#1F2937; padding: 20px 24px;">\n<p style="margin:0 0 8px; font-size:0.72rem; color:#9CA3AF; line-height:1.6;">You received this email because you requested this document on our website.</p>\n<p style="margin:0; font-size:0.72rem; color:#6B7280;">Artchitectours · Barcelona, Spain</p>\n</td></tr>\n</table>\n</div>',
    },
    {
        "name": "Reply Acknowledgement",
        "subject": "Re: {{original_subject}}",
        "content": (
            "<p>Hi {{first_name}},</p>"
            "<p>{{reply_body}}</p>"
            "<p>Thanks,<br/>The Artchitectours Team</p>"
        ),
    },
]


def ensure_predefined_templates(db) -> None:
    """Idempotently makes sure the transactional predefined templates exist,
    independent of the one-time full seed_db() below — safe to call on every
    startup, including against a database that was already seeded/used
    before these templates existed."""
    existing_names = {
        name for (name,) in db.query(Template.name).filter(Template.is_predefined.is_(True)).all()
    }
    added = False
    for t in TRANSACTIONAL_PREDEFINED_TEMPLATES:
        if t["name"] in existing_names:
            continue
        db.add(Template(name=t["name"], subject=t["subject"], content=t["content"], is_predefined=True))
        added = True
    if added:
        db.commit()
    rebrand_predefined_templates(db)


# cf261126 inquiries (client feedback 26/11 B2): earlier seeds shipped these
# predefined templates with "Hirelexa" / unbranded texts. Rows created before
# the fix are updated on startup, but ONLY while a field still holds the exact
# old seeded text, so any edit an admin made is never overwritten.
_LEGACY_TEMPLATE_TEXTS = [
    # (template name, field, old seeded value)
    ("Monthly Newsletter", "subject", "Your monthly update from Hirelexa"),
    ("Inquiry Confirmation", "subject", "We've received your inquiry, {{first_name}}!"),
    ("Inquiry Confirmation", "content", (
        "<h2>Thanks for reaching out, {{first_name}}!</h2>"
        "<p>We've received your inquiry and a member of our team will get back to you shortly.</p>"
        "<p><strong>Your message:</strong> {{message}}</p>"
    )),
    ("Reply Acknowledgement", "content", (
        "<p>Hi {{first_name}},</p>"
        "<p>{{reply_body}}</p>"
        "<p>Thanks,<br/>The Team</p>"
    )),
]


def rebrand_predefined_templates(db) -> None:
    """Idempotent: replaces a predefined template's subject/content with the
    current seed text only when it still equals the old seeded text."""
    current = {t["name"]: t for t in PREDEFINED_TEMPLATES + TRANSACTIONAL_PREDEFINED_TEMPLATES}
    changed = False
    for name, field, old_value in _LEGACY_TEMPLATE_TEXTS:
        new_value = current[name][field]
        rows = (
            db.query(Template)
            .filter(Template.is_predefined.is_(True), Template.name == name)
            .all()
        )
        for row in rows:
            if getattr(row, field) == old_value:
                setattr(row, field, new_value)
                changed = True
    if changed:
        db.commit()


def seed_db():
    db = SessionLocal()
    try:
        if db.query(Contact).count() > 0:
            print("Brevo services already seeded. Skipping.")
            return

        folder = ContactFolder(name=FOLDER_NAME, created_by=None)
        db.add(folder)
        db.commit()
        db.refresh(folder)

        contact_list = ContactList(name=LIST_NAME, description="Default seeded list", folder_id=folder.id)
        db.add(contact_list)
        db.commit()
        db.refresh(contact_list)

        now = datetime.now(timezone.utc)
        contacts_by_email = {}
        for email, first_name, last_name, days_ago, status in SAMPLE_CONTACTS:
            created_at = now - timedelta(days=days_ago)
            contact = Contact(
                email=email,
                first_name=first_name,
                last_name=last_name,
                status=status,
                attributes={},
                folder_id=folder.id,
                created_at=created_at,
                updated_at=created_at,
                unsubscribed_at=(created_at + timedelta(days=2)) if status == ContactStatus.UNSUBSCRIBED else None,
            )
            db.add(contact)
            db.flush()
            db.add(ListMembership(contact_id=contact.id, list_id=contact_list.id))
            contacts_by_email[email] = contact
        db.commit()

        # Predefined templates admin can pick from when composing a campaign.
        templates = []
        for t in PREDEFINED_TEMPLATES:
            template = Template(
                name=t["name"], subject=t["subject"], content=t["content"], is_predefined=True,
            )
            db.add(template)
            templates.append(template)
        db.commit()

        # A real, already-sent campaign — gives the predefined segments (and the
        # campaigns list) genuine data to compute over/display.
        welcome_campaign = Campaign(
            name="Welcome Series",
            subject=templates[0].subject,
            content=templates[0].content,
            list_id=contact_list.id,
            template_id=templates[0].id,
            status=CampaignStatus.SENT,
            sent_at=now - timedelta(days=5),
        )
        db.add(welcome_campaign)
        db.commit()
        db.refresh(welcome_campaign)

        engaged = ["ava.thompson@example.com", "liam.rodriguez@example.com", "sofia.kim@example.com"]
        for email in engaged:
            c = contacts_by_email[email]
            sent_at = now - timedelta(days=5)
            db.add(CampaignSend(
                campaign_id=welcome_campaign.id, contact_id=c.id, status=CampaignSendStatus.SENT,
                sent_at=sent_at, opened_at=sent_at + timedelta(hours=2), clicked_at=sent_at + timedelta(hours=3),
            ))

        unengaged = ["noah.patel@example.com", "mia.johnson@example.com"]
        for email in unengaged:
            c = contacts_by_email[email]
            db.add(CampaignSend(
                campaign_id=welcome_campaign.id, contact_id=c.id, status=CampaignSendStatus.SENT,
                sent_at=now - timedelta(days=10), opened_at=None, clicked_at=None,
            ))

        welcome_campaign.sent_count = len(engaged) + len(unengaged)
        welcome_campaign.open_count = len(engaged)
        welcome_campaign.click_count = len(engaged)

        # 10 distinct small campaigns to one contact -> "Frequently contacted by email"
        frequent_contact = contacts_by_email["ethan.garcia@example.com"]
        for i in range(10):
            blast = Campaign(
                name=f"Automation Blast #{i + 1}",
                subject="Quick update",
                content="<p>Quick update from the team.</p>",
                list_id=contact_list.id,
                status=CampaignStatus.SENT,
                sent_at=now - timedelta(days=i + 1),
                sent_count=1,
            )
            db.add(blast)
            db.flush()
            db.add(CampaignSend(
                campaign_id=blast.id, contact_id=frequent_contact.id,
                status=CampaignSendStatus.SENT, sent_at=now - timedelta(days=i + 1),
            ))

        # Unsubscribed directly off the welcome campaign -> "Unsubscribed after a specific email campaign"
        unsub_contact = contacts_by_email["charlotte.moore@example.com"]
        unsub_contact.unsubscribed_via_campaign_id = welcome_campaign.id
        db.commit()

        # A sample custom segment
        db.add(Segment(
            name="New & Subscribed",
            category=SegmentCategory.DEMOGRAPHICS,
            criteria={
                "match": "all",
                "conditions": [
                    {"field": "status", "operator": "equals", "value": "subscribed"},
                    {"field": "created_at", "operator": "within_days", "value": 30},
                ],
            },
            created_by=None,
        ))
        db.commit()

        # A sample active automation: fires a 2-step welcome sequence whenever
        # a contact joins the seeded list.
        automation = Automation(
            name="Welcome Series Automation",
            status=AutomationStatus.ACTIVE,
            trigger_type=AutomationTriggerType.CONTACT_ADDED_TO_LIST,
            trigger_config={"list_id": contact_list.id},
        )
        db.add(automation)
        db.commit()
        db.refresh(automation)
        db.add(AutomationMessage(
            automation_id=automation.id, step_order=0, delay_minutes=0,
            subject="Welcome, {{first_name}}!",
            content="<p>Hi {{first_name}}, thanks for joining our list!</p>",
        ))
        db.add(AutomationMessage(
            automation_id=automation.id, step_order=1, delay_minutes=60,
            subject="Here's what to explore next, {{first_name}}",
            content="<p>Hi {{first_name}}, here are a few things you might like.</p>",
        ))
        db.commit()

        # Transactional templates + a small history of transactional sends,
        # so the Transactional pages have real statistics/logs to show.
        db.add(TransactionalTemplate(
            name="Booking Confirmation",
            subject="Your booking is confirmed",
            content="<p>Hi {{first_name}}, your booking is confirmed. We can't wait to see you!</p>",
        ))
        db.add(TransactionalTemplate(
            name="Password Reset",
            subject="Reset your password",
            content="<p>Hi {{first_name}}, click the link below to reset your password.</p>",
        ))
        db.commit()

        for i in range(6):
            sent_at = now - timedelta(hours=i * 5)
            db.add(TransactionalEmailLog(
                to_email=f"txn-test-{i}@example.com",
                subject="Your booking is confirmed",
                status=TransactionalStatus.DELIVERED if i != 4 else TransactionalStatus.FAILED,
                sent_at=sent_at,
                opened_at=sent_at + timedelta(minutes=10) if i < 3 else None,
                clicked_at=sent_at + timedelta(minutes=15) if i < 2 else None,
            ))
        for i in range(4):
            db.add(TransactionalSMSLog(
                to_phone=f"+1555000{i:04d}",
                message="Your booking is confirmed.",
                status=TransactionalStatus.DELIVERED if i != 2 else TransactionalStatus.FAILED,
                sent_at=now - timedelta(hours=i * 6),
            ))
        db.commit()

        print(
            f"Seeded brevo_services: 1 folder, 1 list, {len(SAMPLE_CONTACTS)} contacts, "
            f"{len(PREDEFINED_TEMPLATES)} templates, 11 campaigns, campaign engagement history, 1 custom segment."
        )
    finally:
        db.close()

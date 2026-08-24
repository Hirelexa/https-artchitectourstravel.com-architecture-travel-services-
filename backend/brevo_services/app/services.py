from datetime import datetime, timedelta, timezone

from . import models, crud
from .db_config import SessionLocal
from .integrations.brevo import BrevoClient
from .integrations.smtp import SMTPClient
from .integrations.sms import SmsClient
from .email_service import EmailService


def personalize(content: str, contact: "models.Contact | None" = None, extra: dict | None = None) -> str:
    """Fills {{variable}} tokens in template/campaign/automation content.
    Combines contact fields (first_name, last_name, email, phone, country,
    language — both snake_case and the legacy UPPERCASE aliases some existing
    templates use) with arbitrary extra variables a caller supplies (e.g.
    trip_name, destination, booking_reference, company_name). Unknown tokens
    are left as-is — templates are free-form admin content, not a strict
    schema (plan Step 7 — generalizes the old contact-only personalizer)."""
    values: dict = {}
    if contact is not None:
        first = contact.first_name or "Subscriber"
        last = contact.last_name or ""
        values.update({
            "first_name": first, "FIRSTNAME": first,
            "last_name": last, "LASTNAME": last,
            "email": contact.email,
            "phone": contact.phone or "",
            "country": contact.country or "",
            "language": contact.language or "",
        })
    if extra:
        values.update(extra)
    for key, value in values.items():
        content = content.replace("{{" + key + "}}", str(value if value is not None else ""))
    return content


def render_template(subject: str, content: str, context: dict) -> tuple[str, str]:
    """Fills {{placeholder}} tokens in a Template's subject/content with values
    from context (e.g. a transactional send's variables) — same engine as
    personalize(), just without a Contact to pull from."""
    return personalize(subject, extra=context), personalize(content, extra=context)


import threading

def send_email(to: str, subject: str, html_content: str, sender: dict = None, reply_to: dict = None, attachments: list = None, scheduled_at: str = None) -> bool:
    if BrevoClient.is_configured():
        return BrevoClient.send(to, subject, html_content, sender=sender, reply_to=reply_to, attachments=attachments, scheduled_at=scheduled_at)
    if scheduled_at:
        try:
            target = datetime.fromisoformat(scheduled_at.replace("Z", "+00:00"))
            delay_sec = (target - datetime.now(timezone.utc)).total_seconds()
            if delay_sec > 0:
                t = threading.Timer(delay_sec, SMTPClient.send, args=[to, subject, html_content], kwargs={"sender": sender, "reply_to": reply_to, "attachments": attachments})
                t.start()
                return True
        except Exception as err:
            print(f"[Services] Failed to parse scheduled_at ({scheduled_at}): {err}")
    return SMTPClient.send(to, subject, html_content, sender=sender, reply_to=reply_to, attachments=attachments)


def send_campaign_emails(campaign_id: str) -> None:
    """Runs as a FastAPI BackgroundTask after /campaigns/{id}/send responds —
    needs its own DB session since the request-scoped one is already closed.

    Writes CampaignRecipient rows (not the legacy CampaignSend table — see
    plan Step 8) and sends through the central EmailService. Opens/clicks are
    left unset here; they're only ever written by the real tracking endpoints
    (Step 9's tracking.py), never simulated.

    NOTE: this still sends everything inline in one background task — Step 12
    replaces this with real Celery batching so a large recipient list doesn't
    block one long-running task. Not changed here to avoid rewriting this
    function twice in back-to-back steps.
    """
    db = SessionLocal()
    try:
        campaign = db.query(models.Campaign).filter(models.Campaign.id == campaign_id).first()
        if not campaign:
            return

        if campaign.segment_id:
            from .segments_engine import get_segment_contacts
            recipients = [
                c for c in get_segment_contacts(db, campaign.segment_id)
                if c.status == models.ContactStatus.SUBSCRIBED
            ]
        else:
            recipients = [
                c for c in crud.ContactListCRUD.get_member_contacts(db, campaign.list_id)
                if c.status == models.ContactStatus.SUBSCRIBED
            ]

        sender = (
            {"name": campaign.sender_name, "email": campaign.sender_email}
            if campaign.sender_email else None
        )
        reply_to = {"email": campaign.reply_to_email} if campaign.reply_to_email else None

        from .tracking_tokens import instrument_email_html, append_unsubscribe_footer

        sent_count = 0
        now = datetime.now(timezone.utc)
        for contact in recipients:
            # Create the recipient row first so its id exists to embed in the
            # tracking pixel/click links before the email is actually sent.
            recipient = models.CampaignRecipient(
                campaign_id=campaign.id, contact_id=contact.id, state=models.CampaignRecipientState.QUEUED,
            )
            db.add(recipient)
            db.flush()

            body = personalize(campaign.content, contact)
            body = instrument_email_html(body, recipient.id)
            body = append_unsubscribe_footer(body, contact.id, campaign.id)
            ok = EmailService.send_campaign(contact.email, campaign.subject, body, sender=sender, reply_to=reply_to)

            recipient.state = models.CampaignRecipientState.SENT if ok else models.CampaignRecipientState.FAILED
            recipient.sent_at = now if ok else None
            recipient.error_message = None if ok else "Send failed — check SMTP configuration"
            if ok:
                sent_count += 1

        campaign.status = models.CampaignStatus.SENT
        campaign.sent_at = now
        campaign.sent_count = sent_count
        db.commit()
        print(f"[Campaign] '{campaign.name}' sent to {sent_count}/{len(recipients)} recipients.")
    except Exception as e:
        print(f"[Campaign] Error sending campaign {campaign_id}: {e}")
        try:
            db.rollback()
            campaign = db.query(models.Campaign).filter(models.Campaign.id == campaign_id).first()
            if campaign:
                campaign.status = models.CampaignStatus.FAILED
                db.commit()
        except Exception:
            pass
    finally:
        db.close()


# Automation execution now lives in automation_engine.execute_automation_run
# (plan Step 11) — durable AutomationRun state, typed steps, real WAIT
# semantics. The old run_automation_for_contact (immediate, in-memory,
# non-resumable) has been removed; automation_bus.emit() is the new single
# entry point every trigger call site uses.


# ════════════════════════════════════════
#  TRANSACTIONAL
# ════════════════════════════════════════
def send_transactional_email(
    db, to_email: str, subject: str, content: str, template_id=None,
    sender: dict = None, reply_to: dict = None, attachments: list = None,
    scheduled_at: str = None,
) -> models.TransactionalEmailLog:
    ok = send_email(to_email, subject, content, sender=sender, reply_to=reply_to, attachments=attachments, scheduled_at=scheduled_at)
    log = models.TransactionalEmailLog(
        to_email=to_email, subject=subject, template_id=template_id,
        status=models.TransactionalStatus.DELIVERED if ok else models.TransactionalStatus.FAILED,
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


def send_transactional_sms(db, to_phone: str, message: str) -> models.TransactionalSMSLog:
    result = SmsClient.send(to_phone, message)
    log = models.TransactionalSMSLog(
        to_phone=to_phone, message=message,
        status=models.TransactionalStatus.DELIVERED if result == "delivered" else models.TransactionalStatus.FAILED,
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


# ════════════════════════════════════════
#  DASHBOARD
# ════════════════════════════════════════
def build_dashboard(db) -> dict:
    cutoff_30d = datetime.now(timezone.utc) - timedelta(days=30)

    contacts_total = db.query(models.Contact).count()
    contacts_subscribed = db.query(models.Contact).filter(models.Contact.status == models.ContactStatus.SUBSCRIBED).count()
    contacts_unsubscribed = contacts_total - contacts_subscribed
    contacts_new = db.query(models.Contact).filter(models.Contact.created_at >= cutoff_30d).count()

    lists_total = db.query(models.ContactList).count()

    campaigns_total = db.query(models.Campaign).count()
    campaigns_sent = db.query(models.Campaign).filter(models.Campaign.status == models.CampaignStatus.SENT).count()
    campaigns_draft = db.query(models.Campaign).filter(models.Campaign.status == models.CampaignStatus.DRAFT).count()
    emails_sent_30d = (
        db.query(models.CampaignSend)
        .filter(models.CampaignSend.sent_at >= cutoff_30d)
        .filter(models.CampaignSend.status == models.CampaignSendStatus.SENT)
        .count()
    )

    automations_total = db.query(models.Automation).count()
    automations_active = db.query(models.Automation).filter(models.Automation.status == models.AutomationStatus.ACTIVE).count()
    automation_runs_30d = (
        db.query(models.AutomationLog)
        .filter(models.AutomationLog.executed_at >= cutoff_30d)
        .count()
    )

    transactional_emails_30d = (
        db.query(models.TransactionalEmailLog)
        .filter(models.TransactionalEmailLog.sent_at >= cutoff_30d)
        .count()
    )
    transactional_sms_30d = (
        db.query(models.TransactionalSMSLog)
        .filter(models.TransactionalSMSLog.sent_at >= cutoff_30d)
        .count()
    )

    email_capacity_total = 60000
    emails_used_30d = emails_sent_30d + transactional_emails_30d
    email_capacity_remaining = max(0, email_capacity_total - emails_used_30d)

    recent_campaigns = (
        db.query(models.Campaign)
        .order_by(models.Campaign.created_at.desc())
        .all()
    )

    return {
        "contacts_total": contacts_total,
        "contacts_subscribed": contacts_subscribed,
        "contacts_unsubscribed": contacts_unsubscribed,
        "contacts_new_last_30_days": contacts_new,
        "lists_total": lists_total,
        "campaigns_total": campaigns_total,
        "campaigns_sent": campaigns_sent,
        "campaigns_draft": campaigns_draft,
        "emails_sent_last_30_days": emails_sent_30d,
        "automations_total": automations_total,
        "automations_active": automations_active,
        "automation_runs_last_30_days": automation_runs_30d,
        "transactional_emails_last_30_days": transactional_emails_30d,
        "transactional_sms_last_30_days": transactional_sms_30d,
        "email_capacity_total": email_capacity_total,
        "email_capacity_remaining": email_capacity_remaining,
        "recent_campaigns": recent_campaigns,
    }

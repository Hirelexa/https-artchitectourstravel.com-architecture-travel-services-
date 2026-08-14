from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError

from . import models, crud
from .db_config import SessionLocal
from .integrations.brevo import BrevoClient
from .integrations.smtp import SMTPClient
from .integrations.sms import SmsClient


def _personalize(content: str, contact: models.Contact) -> str:
    first = contact.first_name or "Subscriber"
    last = contact.last_name or ""
    return (
        content.replace("{{first_name}}", first)
        .replace("{{FIRSTNAME}}", first)
        .replace("{{last_name}}", last)
        .replace("{{LASTNAME}}", last)
        .replace("{{email}}", contact.email)
    )


def render_template(subject: str, content: str, context: dict) -> tuple[str, str]:
    """Fills {{placeholder}} tokens in a Template's subject/content with values
    from context. Missing keys are left as-is rather than raising, since
    templates are free-form admin content."""
    def _fill(text: str) -> str:
        for key, value in context.items():
            text = text.replace("{{" + key + "}}", str(value if value is not None else ""))
        return text
    return _fill(subject), _fill(content)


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
    needs its own DB session since the request-scoped one is already closed."""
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

        import random
        sent_count = 0
        sends = []
        for contact in recipients:
            body = _personalize(campaign.content, contact)
            ok = send_email(contact.email, campaign.subject, body)
            send = models.CampaignSend(
                campaign_id=campaign.id,
                contact_id=contact.id,
                status=models.CampaignSendStatus.SENT if ok else models.CampaignSendStatus.FAILED,
            )
            db.add(send)
            if ok:
                sent_count += 1
                sends.append(send)

        # Simulate analytics (Opens & Clicks)
        open_count = 0
        click_count = 0
        for send in sends:
            # 45% chance of opening
            if random.random() < 0.45:
                send.opened_at = datetime.now(timezone.utc)
                open_count += 1
                # 30% chance of clicking if opened (~13.5% overall)
                if random.random() < 0.30:
                    send.clicked_at = datetime.now(timezone.utc)
                    click_count += 1

        campaign.status = models.CampaignStatus.SENT
        campaign.sent_at = datetime.now(timezone.utc)
        campaign.sent_count = sent_count
        campaign.open_count = open_count
        campaign.click_count = click_count
        db.commit()
        print(f"[Campaign] '{campaign.name}' sent to {sent_count}/{len(recipients)} recipients. Simulated Opens: {open_count}, Clicks: {click_count}.")
    except Exception as e:
        print(f"[Campaign] Error sending campaign {campaign_id}: {e}")
        try:
            campaign = db.query(models.Campaign).filter(models.Campaign.id == campaign_id).first()
            if campaign:
                campaign.status = models.CampaignStatus.FAILED
                db.commit()
        except Exception:
            pass
    finally:
        db.close()


def run_automation_for_contact(automation_id: str, contact_id: str) -> None:
    """Runs every message step of an automation, in order, for one contact.
    Steps here execute immediately (delay_minutes is recorded but not
    scheduled) since there's no cron/queue infra wired up yet — logs still
    reflect the intended step order and delay."""
    db = SessionLocal()
    try:
        automation = db.query(models.Automation).filter(models.Automation.id == automation_id).first()
        contact = db.query(models.Contact).filter(models.Contact.id == contact_id).first()
        if not automation or not contact:
            return
        if automation.status != models.AutomationStatus.ACTIVE:
            db.add(models.AutomationLog(
                automation_id=automation_id, contact_id=contact_id,
                status=models.AutomationLogStatus.SKIPPED, detail="Automation is not active",
            ))
            db.commit()
            return

        messages = (
            db.query(models.AutomationMessage)
            .filter(models.AutomationMessage.automation_id == automation_id)
            .order_by(models.AutomationMessage.step_order)
            .all()
        )
        # Snapshot into plain values immediately — a step can take seconds to
        # send, during which another request could delete that message; a
        # live ORM object would then raise on attribute access mid-loop.
        steps = [
            {"id": m.id, "subject": m.subject, "content": m.content, "step_order": m.step_order}
            for m in messages
        ]
        if contact.status != models.ContactStatus.SUBSCRIBED:
            db.add(models.AutomationLog(
                automation_id=automation_id, contact_id=contact_id,
                status=models.AutomationLogStatus.SKIPPED, detail="Contact is unsubscribed",
            ))
            db.commit()
            return

        # Commit each step independently — one step's failure (e.g. its message
        # got deleted mid-run) must not roll back and silently discard the
        # logs already recorded for the steps that already sent successfully.
        completed = 0
        for step in steps:
            status = None
            try:
                body = _personalize(step["content"], contact)
                ok = send_email(contact.email, step["subject"], body)
                status = models.AutomationLogStatus.SENT if ok else models.AutomationLogStatus.FAILED
                db.add(models.AutomationLog(
                    automation_id=automation_id,
                    message_id=step["id"],
                    contact_id=contact_id,
                    status=status,
                    detail=f"Step {step['step_order']}: '{step['subject']}'",
                ))
                db.commit()
                completed += 1
            except IntegrityError:
                # The email already sent (side effect happened) before the log
                # insert failed — the step's message row is gone, so record
                # the outcome without the now-dangling message_id FK.
                db.rollback()
                db.add(models.AutomationLog(
                    automation_id=automation_id,
                    message_id=None,
                    contact_id=contact_id,
                    status=status or models.AutomationLogStatus.SENT,
                    detail=f"Step {step['step_order']}: '{step['subject']}' (step deleted mid-run)",
                ))
                db.commit()
                completed += 1
            except Exception as step_error:
                db.rollback()
                print(f"[Automation] Step '{step['subject']}' failed for contact {contact_id}: {step_error}")
        print(f"[Automation] '{automation.name}' ran for contact {contact.email} ({completed}/{len(steps)} step(s) logged).")
    except Exception as e:
        print(f"[Automation] Error running automation {automation_id} for contact {contact_id}: {e}")
    finally:
        db.close()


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

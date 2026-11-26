import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

from . import models, crud
from .config import settings
from .db_config import SessionLocal
from .integrations.brevo import BrevoClient
from .integrations.smtp import SMTPClient, SMTPBatchSession, SMTPNotConfigured, SMTP_NOT_CONFIGURED_MESSAGE
from .integrations.sms import SmsClient
from .email_service import EmailService


# ════════════════════════════════════════
#  PERSONALISATION
# ════════════════════════════════════════
# {{first_name}}, {{ first_name }}, {{FIRSTNAME}}, {{ contact.country }} ...
_TOKEN_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.\-]*)\s*\}\}")

# Placeholders the builder/templates use for the unsubscribe link.
UNSUBSCRIBE_TOKENS = ("unsubscribe", "unsubscribe_url", "unsubscribe_link")
# Stand-in used while links are being click-tracked, so the real unsubscribe
# URL is never wrapped in a tracking redirect.
_UNSUBSCRIBE_SENTINEL = "__ATT_UNSUBSCRIBE_URL__"


def _format_value(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(v) for v in value if v not in (None, ""))
    if isinstance(value, dict):
        return ""
    return str(value)


def contact_variables(contact: "models.Contact") -> dict:
    """Every value a template can reference for a contact: all dictionary
    fields stored in ``attributes`` (city, interests, date_of_birth, ...),
    the real columns, a computed ``age`` and the legacy UPPERCASE aliases."""
    values: dict = {}
    attrs = contact.attributes if isinstance(contact.attributes, dict) else {}
    for key, value in attrs.items():
        if isinstance(key, str):
            values[key] = value

    first = contact.first_name or "Subscriber"
    last = contact.last_name or ""
    values.update({
        "first_name": first, "FIRSTNAME": first,
        "last_name": last, "LASTNAME": last,
        "full_name": f"{contact.first_name or ''} {last}".strip() or first,
        "email": contact.email, "EMAIL": contact.email,
        "phone": contact.phone or "",
        "country": contact.country or attrs.get("country") or "",
        "language": contact.language or attrs.get("language") or "",
    })
    if attrs.get("date_of_birth") and "age" not in values:
        try:
            from .contact_fields import compute_age
            age = compute_age(attrs.get("date_of_birth"))
            if age is not None:
                values["age"] = age
        except Exception:
            pass
    return values


def personalize(
    content: str,
    contact: "models.Contact | None" = None,
    extra: dict | None = None,
    blank_unknown: bool = False,
) -> str:
    """Fills {{variable}} tokens in template/campaign/automation content.

    - Spaces inside the braces are allowed: ``{{ first_name }}``.
    - Lookup is exact first, then case-insensitive, then on the last part of
      a dotted name (``{{ contact.country }}``).
    - Every contact field is available, including dictionary attributes
      (``{{ city }}``, ``{{ interests }}``), plus caller ``extra`` values.
    - Unknown tokens are left as-is unless ``blank_unknown`` is set (campaign
      sends set it so recipients never see raw ``{{ ... }}`` text).
    """
    if not content:
        return content or ""
    values: dict = {}
    if contact is not None:
        values.update(contact_variables(contact))
    if extra:
        values.update(extra)
    lowered = {str(k).lower(): v for k, v in values.items()}

    def _lookup(key: str):
        if key in values:
            return True, values[key]
        if key.lower() in lowered:
            return True, lowered[key.lower()]
        return False, None

    def _sub(match: "re.Match") -> str:
        key = match.group(1)
        found, value = _lookup(key)
        if not found and "." in key:
            found, value = _lookup(key.rsplit(".", 1)[-1])
        if found:
            return _format_value(value)
        return "" if blank_unknown else match.group(0)

    return _TOKEN_RE.sub(_sub, content)


def render_template(subject: str, content: str, context: dict) -> tuple[str, str]:
    """Fills {{placeholder}} tokens in a Template's subject/content with values
    from context (e.g. a transactional send's variables) — same engine as
    personalize(), just without a Contact to pull from."""
    return personalize(subject, extra=context), personalize(content, extra=context)


def has_unsubscribe_token(content: str) -> bool:
    return any(
        (m.group(1).lower() in UNSUBSCRIBE_TOKENS) for m in _TOKEN_RE.finditer(content or "")
    )


def inject_preheader(html: str, preview_text: Optional[str]) -> str:
    """Adds the inbox preview text ("preheader") as a hidden first element of
    the email body — it used to be stored but never sent."""
    text = (preview_text or "").strip()
    if not text:
        return html
    import html as _html
    hidden = (
        '<div style="display:none;font-size:1px;line-height:1px;max-height:0;max-width:0;'
        'opacity:0;overflow:hidden;mso-hide:all;">' + _html.escape(text) + "</div>"
    )
    match = re.search(r"<body[^>]*>", html or "", re.IGNORECASE)
    if match:
        return html[:match.end()] + hidden + html[match.end():]
    return hidden + (html or "")


def render_marketing_email(
    subject: str, content: str, contact: "models.Contact",
    campaign_id: Optional[str] = None, recipient_id: Optional[str] = None,
    preview_text: Optional[str] = None,
) -> Tuple[str, str]:
    """Subject + HTML exactly as one marketing recipient receives it:
    personalised, links click-tracked (when a recipient row exists), open
    pixel, and a real unsubscribe link — in place of the builder's
    {{unsubscribe}} placeholder, or appended as a footer when the content has
    none."""
    from .tracking_tokens import instrument_email_html, append_unsubscribe_footer, unsubscribe_url

    unsubscribe_tokens = {token: _UNSUBSCRIBE_SENTINEL for token in UNSUBSCRIBE_TOKENS}
    had_unsubscribe = has_unsubscribe_token(content)
    rendered_subject = personalize(subject or "", contact, extra={t: "" for t in UNSUBSCRIBE_TOKENS}, blank_unknown=True)
    body = personalize(content or "", contact, extra=unsubscribe_tokens, blank_unknown=True)
    if preview_text:
        body = inject_preheader(body, personalize(preview_text, contact, blank_unknown=True))
    if recipient_id:
        body = instrument_email_html(body, recipient_id)
    body = body.replace(_UNSUBSCRIBE_SENTINEL, unsubscribe_url(contact.id, campaign_id))
    if not had_unsubscribe:
        body = append_unsubscribe_footer(body, contact.id, campaign_id)
    return rendered_subject, body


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


# ════════════════════════════════════════
#  CAMPAIGNS
# ════════════════════════════════════════
EMPTY_AUDIENCE_MESSAGE = "This list/segment has no contacts who agreed to receive marketing."
EMPTY_BODY_MESSAGE = "This campaign has no content. Choose a template or write the email body."

# A campaign "sending" with no progress for this long is reported as stuck
# and can be retried (its worker died, or no worker ever picked it up).
STUCK_AFTER = timedelta(minutes=15)

# Recipient states that mean the email was handed to the SMTP server.
DELIVERED_STATES = (
    models.CampaignRecipientState.SENT,
    models.CampaignRecipientState.DELIVERED,
    models.CampaignRecipientState.OPENED,
    models.CampaignRecipientState.CLICKED,
    models.CampaignRecipientState.UNSUBSCRIBED,
)
FAILED_STATES = (models.CampaignRecipientState.FAILED, models.CampaignRecipientState.BOUNCED)

SMTP_BATCH_SIZE = int(os.getenv("CAMPAIGN_SMTP_BATCH_SIZE", "50"))
# Light throttling between messages so a large send doesn't hit the
# provider's per-second limits (Gmail/Workspace throttle aggressively).
SMTP_THROTTLE_SECONDS = float(os.getenv("CAMPAIGN_SMTP_THROTTLE_SECONDS", "0.2"))
# Total size of all attachments of one campaign. Every recipient gets them,
# and most providers reject messages over ~25 MB once base64-encoded.
ATTACHMENTS_MAX_MB = float(os.getenv("CAMPAIGN_ATTACHMENTS_MAX_MB", "10"))


def smtp_configured() -> bool:
    return SMTPClient.is_configured()


def default_sender() -> dict:
    """Sender used when a campaign doesn't set one."""
    return {
        "name": settings.BREVO_FROM_NAME or "Artchitectours",
        "email": settings.SMTP_FROM or settings.SMTP_USER or settings.BREVO_FROM_EMAIL,
    }


_EMAIL_IN_TEXT_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def campaign_sender(campaign: "models.Campaign", template: "models.Template | None" = None) -> dict:
    """Resolves the From name/address: campaign fields, then the template's,
    then the legacy free-text ``sender`` ("Name <email>" or an email), then
    the configured default."""
    defaults = default_sender()
    email = campaign.sender_email or (template.sender_email if template is not None else None)
    name = campaign.sender_name or (template.sender_name if template is not None else None)
    if not email and campaign.sender:
        found = _EMAIL_IN_TEXT_RE.search(campaign.sender)
        if found:
            email = found.group(0)
            legacy_name = campaign.sender.replace(found.group(0), "").strip(" <>\"'")
            name = name or legacy_name or None
        elif not name:
            name = campaign.sender.strip() or None
    return {"name": name or defaults["name"], "email": email or defaults["email"]}


def campaign_reply_to(campaign: "models.Campaign", template: "models.Template | None" = None) -> Optional[dict]:
    email = campaign.reply_to_email or (template.reply_to_email if template is not None else None)
    return {"email": email} if email else None


def is_marketing_recipient(contact: "models.Contact") -> bool:
    """GDPR: only contacts who are subscribed AND have not refused marketing.
    ``marketing_opt_in`` must not be False (legacy NULL rows are allowed)."""
    return (
        contact is not None
        and bool(contact.email)
        and contact.status == models.ContactStatus.SUBSCRIBED
        and contact.marketing_opt_in is not False
    )


def resolve_campaign_audience(db, campaign: "models.Campaign") -> List["models.Contact"]:
    if campaign.segment_id:
        from .segments_engine import get_segment_contacts
        base = get_segment_contacts(db, campaign.segment_id)
    elif campaign.list_id:
        base = crud.ContactListCRUD.get_member_contacts(db, campaign.list_id)
    else:
        base = []
    seen, audience = set(), []
    for contact in base:
        if contact.id in seen or not is_marketing_recipient(contact):
            continue
        seen.add(contact.id)
        audience.append(contact)
    return audience


def refresh_campaign_content(db, campaign: "models.Campaign") -> "models.Template | None":
    """When the campaign uses a template, always send the template's CURRENT
    html (edits and "Customize in Builder" after the campaign was created
    used to be ignored). Returns the template, if any."""
    if not campaign.template_id:
        return None
    template = db.query(models.Template).filter(models.Template.id == campaign.template_id).first()
    if template is not None and (template.content or "").strip():
        campaign.content = template.content
    return template


def load_campaign_attachments(campaign: "models.Campaign") -> Tuple[List[dict], Optional[str]]:
    """Reads every attachment into memory for the SMTP send. Returns
    (attachments, error). Local uploads are read from UPLOAD_DIR; Cloudinary
    (or other http) uploads are downloaded."""
    import mimetypes
    import urllib.request
    from urllib.parse import urlparse

    limit = int(ATTACHMENTS_MAX_MB * 1024 * 1024)
    loaded, total = [], 0
    for att in campaign.attachments or []:
        url = att.url or ""
        stored_name = os.path.basename(urlparse(url).path) if url else ""
        local_path = os.path.join(settings.UPLOAD_DIR, stored_name) if stored_name else ""
        content = None
        try:
            if local_path and os.path.isfile(local_path):
                with open(local_path, "rb") as fh:
                    content = fh.read()
            elif url.startswith("http"):
                req = urllib.request.Request(url, headers={"User-Agent": "ArtchitectoursMarketing/1.0"})
                with urllib.request.urlopen(req, timeout=20) as res:
                    content = res.read(limit + 1)
        except Exception as e:
            return [], f"Attachment '{att.filename}' could not be read: {e}"
        if content is None:
            return [], f"Attachment '{att.filename}' was not found on the server (uploads folder lost?)."
        total += len(content)
        if total > limit:
            return [], f"Attachments are larger than {ATTACHMENTS_MAX_MB:g} MB in total. Remove some files or share a link instead."
        filename = att.filename or stored_name or "attachment"
        if "." not in filename and "." in stored_name:
            filename = f"{filename}{os.path.splitext(stored_name)[1]}"
        loaded.append({
            "filename": filename,
            "content": content,
            "content_type": mimetypes.guess_type(filename)[0] or "application/octet-stream",
        })
    return loaded, None


def campaign_counts(db, campaign_id: str) -> Tuple[int, int]:
    """(sent, failed) recipient counts, from the per-recipient rows."""
    from sqlalchemy import func
    rows = (
        db.query(models.CampaignRecipient.state, func.count(models.CampaignRecipient.id))
        .filter(models.CampaignRecipient.campaign_id == campaign_id)
        .group_by(models.CampaignRecipient.state)
        .all()
    )
    sent = sum(n for state, n in rows if state in DELIVERED_STATES)
    failed = sum(n for state, n in rows if state in FAILED_STATES)
    return sent, failed


def is_campaign_stuck(campaign: "models.Campaign", now: Optional[datetime] = None) -> bool:
    if campaign.status != models.CampaignStatus.SENDING:
        return False
    last = campaign.last_progress_at or campaign.send_started_at or campaign.created_at
    if last is None:
        return False
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return (now or datetime.now(timezone.utc)) - last > STUCK_AFTER


def _fail_campaign(db, campaign: "models.Campaign", message: str) -> None:
    sent, failed = campaign_counts(db, campaign.id)
    campaign.sent_count = sent
    campaign.failed_count = failed
    campaign.status = models.CampaignStatus.PARTIAL if sent else models.CampaignStatus.FAILED
    campaign.last_error = message[:2000]
    campaign.last_progress_at = datetime.now(timezone.utc)
    db.commit()
    print(f"[Campaign] '{campaign.name}' not sent: {message}")


def send_campaign_emails(campaign_id: str) -> None:
    """Sends a campaign that is in status SENDING. Runs in a Celery worker
    (send_campaign_task) or in-process (see task_dispatch) — exactly one of
    them, never both.

    - Uses the template's current HTML when the campaign has a template.
    - Only contacts who are subscribed and did not refuse marketing.
    - One SMTP connection per batch, light throttling.
    - Each recipient gets a CampaignRecipient row; a retry skips everyone
      already sent and re-tries only failures / never-attempted contacts.
    - Final status is honest: SENT (no failures), PARTIAL (some failed) or
      FAILED (none sent), with ``last_error`` explaining why.
    """
    db = SessionLocal()
    try:
        campaign = db.query(models.Campaign).filter(models.Campaign.id == campaign_id).first()
        if not campaign:
            return
        if campaign.status != models.CampaignStatus.SENDING:
            # Cancelled/paused (or already finished) after it was queued.
            print(f"[Campaign] {campaign_id} is '{campaign.status.value}', not sending")
            return

        now = datetime.now(timezone.utc)
        campaign.send_started_at = now
        campaign.last_progress_at = now
        campaign.last_error = None
        template = refresh_campaign_content(db, campaign)
        db.commit()

        if not smtp_configured():
            _fail_campaign(db, campaign, SMTP_NOT_CONFIGURED_MESSAGE)
            return
        if not (campaign.content or "").strip():
            _fail_campaign(db, campaign, EMPTY_BODY_MESSAGE)
            return

        audience = resolve_campaign_audience(db, campaign)
        campaign.total_recipients = len(audience)
        db.commit()
        if not audience:
            _fail_campaign(db, campaign, EMPTY_AUDIENCE_MESSAGE)
            return

        attachments, attachment_error = load_campaign_attachments(campaign)
        if attachment_error:
            _fail_campaign(db, campaign, attachment_error)
            return

        sender = campaign_sender(campaign, template)
        reply_to = campaign_reply_to(campaign, template)
        existing = {
            r.contact_id: r for r in
            db.query(models.CampaignRecipient).filter(models.CampaignRecipient.campaign_id == campaign.id).all()
        }

        attempted = failed_now = 0
        last_error: Optional[str] = None
        aborted: Optional[str] = None
        with SMTPBatchSession(batch_size=SMTP_BATCH_SIZE) as smtp:
            for contact in audience:
                recipient = existing.get(contact.id)
                if recipient is not None and recipient.state in DELIVERED_STATES:
                    continue  # already sent by an earlier attempt
                if recipient is None:
                    # Created first so its id can be embedded in the tracking
                    # pixel / click links before the email is sent.
                    recipient = models.CampaignRecipient(
                        campaign_id=campaign.id, contact_id=contact.id,
                        state=models.CampaignRecipientState.QUEUED, attempts=0,
                    )
                    db.add(recipient)
                    db.flush()

                recipient.state = models.CampaignRecipientState.SENDING
                recipient.attempts = (recipient.attempts or 0) + 1
                subject, body = render_marketing_email(
                    campaign.subject, campaign.content, contact,
                    campaign_id=campaign.id, recipient_id=recipient.id,
                    preview_text=campaign.preview_text or (template.preview_text if template is not None else None),
                )
                ok, error = smtp.send(
                    contact.email, subject, body, sender=sender, reply_to=reply_to,
                    attachments=attachments or None,
                )
                attempted += 1
                recipient.state = models.CampaignRecipientState.SENT if ok else models.CampaignRecipientState.FAILED
                recipient.sent_at = datetime.now(timezone.utc) if ok else None
                recipient.error_message = None if ok else (error or "Send failed")[:1000]
                if not ok:
                    failed_now += 1
                    last_error = error or "Send failed"
                campaign.last_progress_at = datetime.now(timezone.utc)
                db.commit()

                if smtp.fatal_error:
                    aborted = smtp.fatal_error
                    break
                if SMTP_THROTTLE_SECONDS > 0:
                    time.sleep(SMTP_THROTTLE_SECONDS)

        sent, failed = campaign_counts(db, campaign.id)
        db.refresh(campaign)
        campaign.sent_count = sent
        campaign.failed_count = failed
        not_attempted = max(0, len(audience) - sent - failed)
        if aborted:
            campaign.status = models.CampaignStatus.PARTIAL if sent else models.CampaignStatus.FAILED
            campaign.last_error = (
                f"Sending stopped: {aborted} {not_attempted} contact(s) were not attempted. "
                "Fix the email settings and use Retry."
            )[:2000]
        elif failed == 0:
            campaign.status = models.CampaignStatus.SENT
            campaign.last_error = None
        elif sent == 0:
            campaign.status = models.CampaignStatus.FAILED
            campaign.last_error = f"All {failed} email(s) failed. Last error: {last_error or 'unknown'}"[:2000]
        else:
            campaign.status = models.CampaignStatus.PARTIAL
            campaign.last_error = f"{failed} of {sent + failed} email(s) failed. Last error: {last_error or 'see recipients'}"[:2000]
        if sent:
            campaign.sent_at = campaign.sent_at or datetime.now(timezone.utc)
        campaign.last_progress_at = datetime.now(timezone.utc)
        db.commit()
        print(f"[Campaign] '{campaign.name}' finished: {campaign.status.value}, sent {sent}, failed {failed} (attempted now: {attempted})")
    except SMTPNotConfigured as e:
        _safe_fail(db, campaign_id, str(e))
    except Exception as e:
        print(f"[Campaign] Error sending campaign {campaign_id}: {e}")
        _safe_fail(db, campaign_id, f"Unexpected error while sending: {e}")
    finally:
        db.close()


def _safe_fail(db, campaign_id: str, message: str) -> None:
    try:
        db.rollback()
        campaign = db.query(models.Campaign).filter(models.Campaign.id == campaign_id).first()
        if campaign:
            _fail_campaign(db, campaign, message)
    except Exception as inner:
        print(f"[Campaign] Could not record failure for {campaign_id}: {inner}")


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

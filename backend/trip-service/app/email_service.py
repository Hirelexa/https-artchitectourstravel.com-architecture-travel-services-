import logging
import os
from html import escape

logger = logging.getLogger(__name__)


def _smtp_configured() -> bool:
    return bool(os.getenv("SMTP_HOST") and os.getenv("SMTP_USER") and os.getenv("SMTP_PASS"))


def send_email(to: str, subject: str, body: str, attachments: list | None = None) -> bool:
    """Tries the Brevo HTTP API first (same integration brevo_services already
    uses), falling back to raw SMTP. This matters specifically because AWS EC2
    blocks outbound SMTP ports (25/465/587) by default — SMTP can work fine from
    a local/office network and silently fail (connection timeout) once deployed,
    while the Brevo API call goes out over plain HTTPS (443) and isn't affected.
    Never raises; logs and returns False on failure so callers (e.g. the
    newsletter subscribe endpoint) never break because of it."""
    try:
        from backend.brevo_services.app.integrations.brevo import BrevoClient
        if BrevoClient.is_configured():
            ok = BrevoClient.send(to, subject, body, attachments=attachments)
            if ok:
                return True
            logger.warning("Brevo API send to %s failed, falling back to SMTP", to)
    except Exception:
        logger.exception("Brevo API send to %s errored, falling back to SMTP", to)

    if not _smtp_configured():
        logger.warning(
            "SMTP not configured (SMTP_HOST=%r, SMTP_USER=%r, SMTP_PASS set=%s) — skipping send to %s",
            os.getenv("SMTP_HOST"), os.getenv("SMTP_USER"), bool(os.getenv("SMTP_PASS")), to,
        )
        return False

    # Shared SMTP client (plan Step 19) — this was previously its own
    # duplicate smtplib/MIME implementation, identical in substance to
    # brevo_services' and the other two services' copies.
    try:
        from backend.brevo_services.app.integrations.smtp import SMTPClient
        return SMTPClient.send(to=to, subject=subject, body=body, attachments=attachments)
    except Exception:
        logger.exception("SMTP send to %s failed", to)
        return False


def _registry_email(key: str, lang: str | None, variables: dict):
    """Admin-editable automatic email (we_travel email_registry, client feedback
    02/11 #13): (subject, html), "__disabled__" if the admin switched it off, or
    None when the registry is unavailable (callers then use their built-in email)."""
    try:
        from backend.we_travel_service.app import email_registry as reg

        return reg.resolve_with_session(key, lang, variables)
    except Exception:
        logger.exception("Email registry unavailable for %s", key)
        return None


def _send_registry(to: str, key: str, lang: str | None, variables: dict, attachments: list | None = None):
    """True/False when the registry handled it, None to fall back."""
    res = _registry_email(key, lang, variables)
    if res is None:
        return None
    if isinstance(res, str):  # disabled by the admin
        logger.info("Email %s disabled in Admin → Email templates; not sent to %s", key, to)
        return False
    subject, html = res
    return send_email(to, subject, html, attachments=attachments)


def _button(label: str, url: str | None) -> str:
    try:
        from backend.we_travel_service.app.email_registry import button_html

        return button_html(label, url)
    except Exception:
        return ""


_BUTTONS = {
    "download": {"en": "Download the PDF", "es": "Descargar el PDF", "fr": "Télécharger le PDF"},
    "trip": {"en": "View the trip", "es": "Ver el viaje", "fr": "Voir le voyage"},
}


def _lang2(lang: str | None) -> str:
    try:
        from backend.we_travel_service.app.email_registry import normalize_lang

        return normalize_lang(lang)
    except Exception:
        return "en"


def _fmt_dmy(value) -> str:
    """date / datetime / 'YYYY-MM-DD…' → 'DD/MM/YYYY' (the calendar day as given); '' if empty."""
    if value in (None, ""):
        return ""
    if hasattr(value, "year") and hasattr(value, "day"):
        return f"{value.day:02d}/{value.month:02d}/{value.year:04d}"
    text = str(value).strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return f"{text[8:10]}/{text[5:7]}/{text[0:4]}"
    return text


def send_team_notification(inquiry: dict, lang: str | None = None, club: bool = False) -> bool:
    """New contact-form enquiry → the team inbox (TEAM_NOTIFICATION_EMAIL,
    default info@artchitectours.com). Client feedback 02/11 #13."""
    # Recipients: Admin → Company & email settings (client feedback 27/10 B3);
    # Club membership applications: the recipients set on the Club page
    # (QA 12/12 #2), else the same team emails. TEAM_NOTIFICATION_EMAIL only
    # when the setting can't be read.
    try:
        from backend.we_travel_service.app.site_settings import club_recipients, team_emails

        recipients = club_recipients() if club else team_emails()
    except Exception:
        recipients = [os.getenv("TEAM_NOTIFICATION_EMAIL", "info@artchitectours.com").strip()]
    recipients = [r for r in recipients if r]
    if not recipients or os.getenv("TEAM_NOTIFICATION_ENABLED", "1") == "0":
        return False
    try:
        from backend.we_travel_service.app.email_registry import details_table

        table = details_table([
            ("Name", f"{inquiry.get('first_name') or ''} {inquiry.get('last_name') or ''}".strip()),
            ("Email", inquiry.get("email")), ("Phone", inquiry.get("phone")),
            ("Type", inquiry.get("inquiry_type")), ("Destination", inquiry.get("destination")),
            # DD/MM/YYYY (client feedback 25/11 #2.4); empty rows are skipped.
            ("Preferred date", _fmt_dmy(inquiry.get("preferred_date"))),
            ("Group size", inquiry.get("group_size")), ("Language", inquiry.get("language")),
            ("Source", inquiry.get("source")),
        ])
    except Exception:
        table = ""
    variables = {
        **{k: ("" if v is None else v) for k, v in inquiry.items()},
        "preferred_date": _fmt_dmy(inquiry.get("preferred_date")),
        "details_table": table,
    }
    # The team reads these in English unless TEAM_NOTIFICATION_LANG says otherwise.
    sent = False
    for to in recipients:
        res = _send_registry(to, "contact_team_notification", os.getenv("TEAM_NOTIFICATION_LANG", lang or "en"), variables)
        sent = bool(res) or sent
    return sent


def _predefined_template(name: str) -> "tuple[str, str] | None":
    """Looks up a predefined template row from brevo.templates (shared Postgres
    instance, cross-schema — same raw-SQL pattern this service already uses to
    read/write brevo.contacts). Opens its own short-lived session since this
    runs from a FastAPI BackgroundTask, after the request's own session has
    already closed. Returns None if brevo_services hasn't seeded the template
    yet or the DB call fails, so callers can fall back to a hardcoded email."""
    try:
        from sqlalchemy import text
        from backend.database import SessionLocal
        db = SessionLocal()
        try:
            row = db.execute(
                text("SELECT subject, content FROM brevo.templates WHERE name = :name AND is_predefined = true LIMIT 1"),
                {"name": name},
            ).fetchone()
            return (row[0], row[1]) if row else None
        finally:
            db.close()
    except Exception:
        logger.exception("Failed to load predefined template %r", name)
        return None


def send_welcome_email(email: str, first_name: str | None = None, lang: str | None = None) -> bool:
    handled = _send_registry(email, "newsletter_welcome", lang, {"first_name": first_name or ""})
    if handled is not None:
        return handled
    template = _predefined_template("Newsletter Welcome")
    if template:
        subject, body = template
        subject = subject.replace("{{first_name}}", first_name or "there")
        body = body.replace("{{first_name}}", first_name or "there")
        return send_email(email, subject, body)

    subject = "Welcome to Artchitectours"
    body = """
    <div style="background:#F3F4F1; padding: 24px 12px; font-family: Arial, Helvetica, sans-serif;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px; margin:0 auto; background:#fff; border-radius:16px; overflow:hidden;">
      <tr><td style="background:#1F2937; padding: 18px 24px;">
        <span style="color:#fff; font-size:1rem; font-weight:800; letter-spacing:0.05em;">ARTCHITECTOURS</span>
      </td></tr>
      <tr><td style="padding: 32px 24px;">
        <div style="font-size:1.4rem; font-weight:800; color:#1F2937; margin-bottom:12px;">You're subscribed!</div>
        <p style="margin: 0 0 16px; line-height: 1.6; color: #4B5563; font-size:0.9rem;">
          Thanks for subscribing to Artchitectours trip updates. We'll email you whenever we publish a new architectural trip —
          with the destination, dates, and a link to book your spot.
        </p>
      </td></tr>
      <tr><td style="background:#1F2937; padding: 20px 24px;">
        <p style="margin:0 0 8px; font-size:0.72rem; color:#9CA3AF; line-height:1.6;">You're receiving this email because you subscribed to Artchitectours trip updates.</p>
        <p style="margin:0; font-size:0.72rem; color:#6B7280;">Artchitectours · Barcelona, Spain</p>
      </td></tr>
    </table>
    </div>
    """.strip()
    return send_email(email, subject, body)


def send_inquiry_confirmation_email(
    email: str,
    first_name: str | None = None,
    message: str | None = None,
    lang: str | None = None,
    inquiry_type: str | None = None,
    destination: str | None = None,
) -> bool:
    # Client feedback 02/12 §1.3: a Club application gets its own confirmation,
    # which says the Artchitectours Passport is included with the membership.
    # Same rule as the one-application-per-email check (type OR destination).
    from backend.we_travel_service.app.unique_constraints_021226 import is_club_application

    is_club = is_club_application(inquiry_type, destination)
    handled = _send_registry(email, "club_application_confirmation" if is_club else "contact_confirmation", lang, {
        "first_name": first_name or "", "message": message or "",
        "inquiry_type": inquiry_type or "", "destination": destination or "",
    })
    if handled is not None:
        return handled
    template = None if is_club else _predefined_template("Inquiry Confirmation")
    name = first_name or "there"
    if template:
        subject, body = template
        subject = subject.replace("{{first_name}}", name)
        # The template is HTML; the visitor's own text is escaped (cf261126 inquiries).
        body = body.replace("{{first_name}}", escape(name)).replace(
            "{{message}}", escape(message or "").replace(chr(10), "<br>")
        )
        return send_email(email, subject, body)

    subject = "We've received your inquiry | Artchitectours"
    intro = "We've received your inquiry and a member of our team will get back to you shortly."
    if is_club:
        subject = "We've received your Architecture Trips Club application | Artchitectours"
        intro = (
            "We've received your application to the Architecture Trips Club and will review it within 48 hours. "
            "Your Artchitectours Passport is included with your membership: we will send it to you by email "
            "with your welcome to the Club."
        )
    body = f"""
    <div style="background:#F3F4F1; padding: 24px 12px; font-family: Arial, Helvetica, sans-serif;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px; margin:0 auto; background:#fff; border-radius:16px; overflow:hidden;">
      <tr><td style="background:#1F2937; padding: 18px 24px;">
        <span style="color:#fff; font-size:1rem; font-weight:800; letter-spacing:0.05em;">ARTCHITECTOURS</span>
      </td></tr>
      <tr><td style="padding: 32px 24px;">
        <div style="font-size:1.4rem; font-weight:800; color:#1F2937; margin-bottom:12px;">Thanks for reaching out, {escape(name)}!</div>
        <p style="margin: 0 0 16px; line-height: 1.6; color: #4B5563; font-size:0.9rem;">
          {intro}
        </p>
      </td></tr>
    </table>
    </div>
    """.strip()
    return send_email(email, subject, body)


def _download_email_fallback(kind: str, name: str, trip_title: str, url: str, is_pdf: bool) -> "tuple[str, str]":
    from html import escape

    if kind == "catalogue":
        subject = "Your Artchitectours trips catalogue"
        heading = f"Here is our trips catalogue, {escape(name)}"
        intro = (
            "Thank you for your interest in our architecture trips. Inside you will find every "
            "itinerary we offer — all of them can be adapted to your group, dates and budget."
        )
        cta = "Download the catalogue" if is_pdf else "Browse the catalogue"
    else:
        subject = f"Programme: {trip_title}"
        heading = f"The programme of {escape(trip_title)}"
        intro = (
            f"Hi {escape(name)}, here is the full day-by-day programme of this trip, with the "
            "visits, hotels and practical information."
        )
        cta = "Download the programme" if is_pdf else "View the programme"
    safe_url = escape(url, quote=True)
    body = f"""
    <div style="background:#F3F4F1; padding: 24px 12px; font-family: Arial, Helvetica, sans-serif;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px; margin:0 auto; background:#fff; border:1px solid #1F2937;">
      <tr><td style="background:#1F2937; padding: 18px 24px;">
        <span style="color:#fff; font-size:1rem; font-weight:800; letter-spacing:0.05em;">ARTCHITECTOURS</span>
      </td></tr>
      <tr><td style="padding: 32px 24px;">
        <div style="font-size:1.4rem; font-weight:800; color:#1F2937; margin-bottom:12px; text-transform:uppercase;">{heading}</div>
        <p style="margin: 0 0 24px; line-height: 1.6; color: #4B5563; font-size:0.95rem;">{intro}</p>
        <a href="{safe_url}" style="display:inline-block; background:#f05d3b; color:#1F2937; font-weight:800; text-decoration:none; text-transform:uppercase; letter-spacing:0.1em; font-size:0.85rem; padding:14px 22px; border:1px solid #1F2937;">{cta} &rarr;</a>
        <p style="margin: 24px 0 0; line-height: 1.6; color: #4B5563; font-size:0.85rem;">
          Questions or want a tailor-made version? Just reply to this email or write to info@artchitectours.com.
        </p>
      </td></tr>
      <tr><td style="background:#1F2937; padding: 20px 24px;">
        <p style="margin:0 0 8px; font-size:0.72rem; color:#9CA3AF; line-height:1.6;">You received this email because you requested this document on our website.</p>
        <p style="margin:0; font-size:0.72rem; color:#6B7280;">Artchitectours · Barcelona, Spain</p>
      </td></tr>
    </table>
    </div>
    """.strip()
    return subject, body


def send_download_email(
    email: str,
    first_name: str | None,
    kind: str,
    trip_title: str | None,
    download_url: str,
    is_pdf: bool,
    lang: str | None = None,
    attachment: dict | None = None,
    trip_url: str | None = None,
) -> bool:
    """Lead-magnet email for the trips website's email-gated downloads, in the
    visitor's language, with the PDF attached when available. Editable in
    Admin → Email templates ("Catalogue PDF delivery" / "Trip programme PDF
    delivery"); falls back to the built-in HTML below."""
    code = _lang2(lang)
    handled = _send_registry(
        email,
        "catalogue_download" if kind == "catalogue" else "programme_download",
        code,
        {
            "first_name": first_name or "",
            "trip_name": trip_title or "",
            "trip_url": trip_url or "",
            "download_url": download_url,
            "download_button": _button(_BUTTONS["download"][code], download_url),
        },
        attachments=[attachment] if attachment else None,
    )
    if handled is not None:
        return handled
    name = first_name or "there"
    title = trip_title or "your trip"
    template = _predefined_template("Catalogue Download" if kind == "catalogue" else "Programme Download")
    if template:
        from html import escape

        subject, body = template
        for key, plain, html_value in (
            ("{{first_name}}", name, escape(name)),
            ("{{trip_title}}", title, escape(title)),
            ("{{download_url}}", download_url, escape(download_url, quote=True)),
        ):
            subject = subject.replace(key, plain)
            body = body.replace(key, html_value)
        return send_email(email, subject, body)
    subject, body = _download_email_fallback(kind, name, title, download_url, is_pdf)
    return send_email(email, subject, body)

import logging
import os

logger = logging.getLogger(__name__)


def _smtp_configured() -> bool:
    return bool(os.getenv("SMTP_HOST") and os.getenv("SMTP_USER") and os.getenv("SMTP_PASS"))


def send_email(to: str, subject: str, body: str) -> bool:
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
            ok = BrevoClient.send(to, subject, body)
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
        return SMTPClient.send(to=to, subject=subject, body=body)
    except Exception:
        logger.exception("SMTP send to %s failed", to)
        return False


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


def send_welcome_email(email: str, first_name: str | None = None) -> bool:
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
        <span style="color:#fff; font-size:1rem; font-weight:800; letter-spacing:0.05em;">🅰 ARTCHITECTOURS</span>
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


def send_inquiry_confirmation_email(email: str, first_name: str | None = None, message: str | None = None) -> bool:
    template = _predefined_template("Inquiry Confirmation")
    name = first_name or "there"
    if template:
        subject, body = template
        subject = subject.replace("{{first_name}}", name)
        body = body.replace("{{first_name}}", name).replace("{{message}}", message or "")
        return send_email(email, subject, body)

    subject = "We've received your inquiry"
    body = f"""
    <div style="background:#F3F4F1; padding: 24px 12px; font-family: Arial, Helvetica, sans-serif;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px; margin:0 auto; background:#fff; border-radius:16px; overflow:hidden;">
      <tr><td style="background:#1F2937; padding: 18px 24px;">
        <span style="color:#fff; font-size:1rem; font-weight:800; letter-spacing:0.05em;">🅰 ARTCHITECTOURS</span>
      </td></tr>
      <tr><td style="padding: 32px 24px;">
        <div style="font-size:1.4rem; font-weight:800; color:#1F2937; margin-bottom:12px;">Thanks for reaching out, {name}!</div>
        <p style="margin: 0 0 16px; line-height: 1.6; color: #4B5563; font-size:0.9rem;">
          We've received your inquiry and a member of our team will get back to you shortly.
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
) -> bool:
    """Lead-magnet email for the trips website's email-gated downloads.
    Admin-editable via the predefined Brevo templates "Catalogue Download" /
    "Programme Download"; falls back to the built-in HTML below."""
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

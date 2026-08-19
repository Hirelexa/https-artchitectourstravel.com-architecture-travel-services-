import logging
import os
import smtplib
import ssl
from email.mime.text import MIMEText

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

    host = os.getenv("SMTP_HOST")
    port = int(os.getenv("SMTP_PORT", "587"))
    secure = os.getenv("SMTP_SECURE", "false").lower() == "true"
    user = os.getenv("SMTP_USER")
    password = os.getenv("SMTP_PASS")
    from_addr = os.getenv("SMTP_FROM") or user

    msg = MIMEText(body, "html")
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to

    try:
        # Without a timeout, a stuck/unreachable SMTP host hangs this call
        # indefinitely — and since this runs from a sync request handler, that
        # freezes the whole app for every other request too, not just this one.
        if secure:
            with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=15) as server:
                server.login(user, password)
                server.sendmail(from_addr, [to], msg.as_string())
        else:
            with smtplib.SMTP(host, port, timeout=15) as server:
                server.starttls(context=ssl.create_default_context())
                server.login(user, password)
                server.sendmail(from_addr, [to], msg.as_string())
        return True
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

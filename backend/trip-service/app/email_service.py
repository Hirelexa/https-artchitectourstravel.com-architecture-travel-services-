import logging
import os
import smtplib
import ssl
from email.mime.text import MIMEText

logger = logging.getLogger(__name__)


def _smtp_configured() -> bool:
    return bool(os.getenv("SMTP_HOST") and os.getenv("SMTP_USER") and os.getenv("SMTP_PASS"))


def send_email(to: str, subject: str, body: str) -> bool:
    """Reads SMTP credentials from the environment (shared repo-root .env) — no
    credentials are hardcoded here. Never raises; logs and returns False on failure
    so callers (e.g. the newsletter subscribe endpoint) never break because of it."""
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


def send_welcome_email(email: str) -> bool:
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

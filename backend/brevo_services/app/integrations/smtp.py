import smtplib
import ssl
from email.mime.text import MIMEText

from ..config import settings


class SMTPClient:
    """Direct SMTP send — the working send path in dev since real SMTP creds
    are already configured; used whenever BREVO_API_KEY isn't set."""

    @staticmethod
    def send(to: str, subject: str, body: str) -> bool:
        if not (settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASS):
            return False

        msg = MIMEText(body, "html")
        msg["Subject"] = subject
        msg["From"] = settings.SMTP_FROM or settings.SMTP_USER
        msg["To"] = to

        try:
            # Without a timeout, a stuck/unreachable SMTP host hangs this call
            # indefinitely — and since this runs from a sync request handler,
            # that freezes the whole app for every other request too.
            if settings.SMTP_SECURE:
                with smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, context=ssl.create_default_context(), timeout=15) as server:
                    server.login(settings.SMTP_USER, settings.SMTP_PASS)
                    server.sendmail(msg["From"], [to], msg.as_string())
            else:
                with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
                    server.starttls(context=ssl.create_default_context())
                    server.login(settings.SMTP_USER, settings.SMTP_PASS)
                    server.sendmail(msg["From"], [to], msg.as_string())
            return True
        except Exception as e:
            print(f"[SMTP] Failed to send to {to}: {e}")
            return False

import base64
import smtplib
import ssl
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication

from ..config import settings


class SMTPClient:
    """Direct SMTP send — the working send path in dev since real SMTP creds
    are already configured; used whenever BREVO_API_KEY isn't set."""

    @staticmethod
    def send(to: str, subject: str, body: str, sender: dict = None, reply_to: dict = None, attachments: list = None) -> bool:
        if not (settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASS):
            return False

        if attachments:
            msg = MIMEMultipart()
            msg.attach(MIMEText(body, "html"))
            for a in attachments:
                part = MIMEApplication(base64.b64decode(a["content_base64"]), Name=a["filename"])
                part["Content-Disposition"] = f'attachment; filename="{a["filename"]}"'
                msg.attach(part)
        else:
            msg = MIMEText(body, "html")

        msg["Subject"] = subject
        from_email = (sender.get("email") if sender else None) or settings.SMTP_FROM or settings.SMTP_USER
        from_name = sender.get("name") if sender else None
        msg["From"] = f'{from_name} <{from_email}>' if from_name else from_email
        msg["To"] = to
        if reply_to and reply_to.get("email"):
            msg["Reply-To"] = f'{reply_to["name"]} <{reply_to["email"]}>' if reply_to.get("name") else reply_to["email"]

        try:
            # Without a timeout, a stuck/unreachable SMTP host hangs this call
            # indefinitely — and since this runs from a sync request handler,
            # that freezes the whole app for every other request too.
            if settings.SMTP_SECURE:
                with smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, context=ssl.create_default_context(), timeout=15) as server:
                    server.login(settings.SMTP_USER, settings.SMTP_PASS)
                    server.sendmail(from_email, [to], msg.as_string())
            else:
                with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
                    server.starttls(context=ssl.create_default_context())
                    server.login(settings.SMTP_USER, settings.SMTP_PASS)
                    server.sendmail(from_email, [to], msg.as_string())
            return True
        except Exception as e:
            print(f"[SMTP] Failed to send to {to}: {e}")
            return False

import smtplib
import ssl
from email.mime.text import MIMEText

from ..config import settings


class SMTPClient:
    @staticmethod
    def send(to: str, subject: str, body: str) -> bool:
        if not (settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASS):
            return False

        msg = MIMEText(body, "html")
        msg["Subject"] = subject
        msg["From"] = settings.SMTP_FROM or settings.SMTP_USER
        msg["To"] = to

        if settings.SMTP_SECURE:
            with smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, context=ssl.create_default_context()) as server:
                server.login(settings.SMTP_USER, settings.SMTP_PASS)
                server.sendmail(msg["From"], [to], msg.as_string())
        else:
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
                server.starttls(context=ssl.create_default_context())
                server.login(settings.SMTP_USER, settings.SMTP_PASS)
                server.sendmail(msg["From"], [to], msg.as_string())
        return True

import base64
import mimetypes
import smtplib
import ssl
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email import encoders
from email.mime.base import MIMEBase
from email.utils import formataddr
from typing import List, Optional, Tuple

from ..config import settings


class SMTPNotConfigured(RuntimeError):
    """Raised (and reported to the admin) instead of silently "sending"
    nothing when SMTP_HOST / SMTP_USER / SMTP_PASS are missing."""


SMTP_NOT_CONFIGURED_MESSAGE = (
    "Email sending is not configured on the server (SMTP_HOST, SMTP_USER and SMTP_PASS "
    "must be set). No emails were sent."
)


def _attachment_bytes(a: dict) -> bytes:
    if a.get("content") is not None:
        return a["content"]
    return base64.b64decode(a["content_base64"])


def build_message(
    to: str, subject: str, body: str, sender: dict = None, reply_to: dict = None,
    attachments: list = None,
) -> Tuple[str, "MIMEText | MIMEMultipart"]:
    """Builds the MIME message. Returns (envelope_from, message).

    Attachments are dicts with ``filename`` and either raw ``content`` bytes
    or ``content_base64`` (the transactional API's format)."""
    if attachments:
        msg = MIMEMultipart()
        msg.attach(MIMEText(body, "html", "utf-8"))
        for a in attachments:
            filename = a.get("filename") or "attachment"
            ctype = a.get("content_type") or mimetypes.guess_type(filename)[0] or "application/octet-stream"
            maintype, _, subtype = ctype.partition("/")
            part = MIMEBase(maintype or "application", subtype or "octet-stream", name=filename)
            part.set_payload(_attachment_bytes(a))
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", "attachment", filename=filename)
            msg.attach(part)
    else:
        msg = MIMEText(body, "html", "utf-8")

    msg["Subject"] = subject
    # From info@artchitectours.com, replies to the team inbox, unless the
    # caller sets them (integrations/identity.py, client decision 13/12).
    from .identity import with_defaults

    sender, reply_to = with_defaults(sender, reply_to)
    from_email = sender.get("email")
    from_name = sender.get("name")
    msg["From"] = formataddr((from_name, from_email)) if from_name else from_email
    msg["To"] = to
    if reply_to and reply_to.get("email"):
        msg["Reply-To"] = formataddr((reply_to["name"], reply_to["email"])) if reply_to.get("name") else reply_to["email"]
    return from_email, msg


class SMTPClient:
    """Direct SMTP send — the only provider used by the marketing platform
    (campaigns, automations, test sends)."""

    @staticmethod
    def is_configured() -> bool:
        return bool(settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASS)

    @staticmethod
    def _connect() -> smtplib.SMTP:
        # Without a timeout, a stuck/unreachable SMTP host hangs this call
        # indefinitely — and since this can run from a sync request handler,
        # that would freeze the whole app for every other request too.
        if settings.SMTP_SECURE:
            server = smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, context=ssl.create_default_context(), timeout=15)
        else:
            server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15)
            server.starttls(context=ssl.create_default_context())
        server.login(settings.SMTP_USER, settings.SMTP_PASS)
        return server

    @staticmethod
    def send_with_error(
        to: str, subject: str, body: str, sender: dict = None, reply_to: dict = None, attachments: list = None,
    ) -> Tuple[bool, Optional[str]]:
        """One-off send on its own connection. Returns (ok, error_message)."""
        if not SMTPClient.is_configured():
            print(f"[SMTP] Not configured — email to {to} NOT sent")
            return False, SMTP_NOT_CONFIGURED_MESSAGE
        try:
            from_email, msg = build_message(to, subject, body, sender, reply_to, attachments)
            server = SMTPClient._connect()
            try:
                server.sendmail(from_email, [to], msg.as_string())
            finally:
                try:
                    server.quit()
                except Exception:
                    pass
            return True, None
        except Exception as e:
            print(f"[SMTP] Failed to send to {to}: {e}")
            return False, _describe_error(e)

    @staticmethod
    def send(to: str, subject: str, body: str, sender: dict = None, reply_to: dict = None, attachments: list = None) -> bool:
        ok, _ = SMTPClient.send_with_error(to, subject, body, sender=sender, reply_to=reply_to, attachments=attachments)
        return ok


def _describe_error(e: Exception) -> str:
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return "The email server rejected the login (check SMTP_USER / SMTP_PASS; Gmail needs an app password)."
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        return "The email server refused this recipient address."
    if isinstance(e, smtplib.SMTPSenderRefused):
        return "The email server refused the sender address (it must be allowed for this SMTP account)."
    if isinstance(e, smtplib.SMTPConnectError) or (
        isinstance(e, OSError) and not isinstance(e, smtplib.SMTPException)
    ):
        return f"Could not connect to the email server: {e}"
    return str(e)[:500] or e.__class__.__name__


class SMTPBatchSession:
    """Reuses one authenticated SMTP connection for a batch of campaign
    emails instead of a new connect+login per recipient (which is slow and
    trips provider rate limits). Reconnects automatically after
    ``batch_size`` messages or if the server drops the connection.

    Usage::

        with SMTPBatchSession(batch_size=50) as smtp:
            ok, err = smtp.send(to, subject, html, sender=..., attachments=...)
    """

    def __init__(self, batch_size: int = 50):
        self.batch_size = max(1, batch_size)
        self._server: Optional[smtplib.SMTP] = None
        self._sent_on_connection = 0
        # Set when the connection/login itself fails — the caller should stop
        # instead of failing every remaining recipient one by one.
        self.fatal_error: Optional[str] = None

    def __enter__(self) -> "SMTPBatchSession":
        if not SMTPClient.is_configured():
            raise SMTPNotConfigured(SMTP_NOT_CONFIGURED_MESSAGE)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._close()

    def _close(self) -> None:
        if self._server is not None:
            try:
                self._server.quit()
            except Exception:
                pass
        self._server = None
        self._sent_on_connection = 0

    def _ensure(self) -> smtplib.SMTP:
        if self._server is not None and self._sent_on_connection >= self.batch_size:
            self._close()
        if self._server is None:
            self._server = SMTPClient._connect()
            self._sent_on_connection = 0
        return self._server

    def send(
        self, to: str, subject: str, body: str, sender: dict = None, reply_to: dict = None,
        attachments: List[dict] = None,
    ) -> Tuple[bool, Optional[str]]:
        try:
            from_email, msg = build_message(to, subject, body, sender, reply_to, attachments)
        except Exception as e:
            return False, f"Could not build the email: {e}"

        for attempt in range(2):
            try:
                server = self._ensure()
            except Exception as e:
                self.fatal_error = _describe_error(e)
                print(f"[SMTP] Connection/login failed: {e}")
                return False, self.fatal_error
            try:
                server.sendmail(from_email, [to], msg.as_string())
                self._sent_on_connection += 1
                return True, None
            except smtplib.SMTPServerDisconnected as e:
                # The server closed an idle/over-used connection — reconnect once.
                self._close()
                if attempt == 1:
                    return False, _describe_error(e)
            except smtplib.SMTPRecipientsRefused as e:
                return False, _describe_error(e)
            except Exception as e:
                print(f"[SMTP] Failed to send to {to}: {e}")
                # Unknown state — start the next message on a fresh connection.
                self._close()
                return False, _describe_error(e)
        return False, "Unknown SMTP error"

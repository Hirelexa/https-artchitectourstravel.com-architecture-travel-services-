"""The native marketing platform's single email-sending facade (plan Step 6 /
Phase 10) — used by campaign sends, automation "send email" steps, and admin
test-sends. Provider-neutral by design (the interface doesn't assume SMTP),
but the only provider actually wired in is SMTP: this module never calls the
Brevo API, per the project's absolute rule against depending on Brevo SaaS.

This is deliberately scoped to the *marketing* platform's own sends. The
pre-existing transactional senders elsewhere (auth-service OTP, trip-service/
tours_service inquiry confirmations, we_travel_service booking/payment/
invoice emails) are untouched by this step — consolidating those is Step 19
(production hardening), once this service has proven itself on the lower-risk
campaign/automation traffic first.
"""
from typing import List, Optional, Protocol

from .integrations.smtp import SMTPClient


class EmailProvider(Protocol):
    def send(
        self, to: str, subject: str, body: str,
        sender: Optional[dict] = None, reply_to: Optional[dict] = None,
        attachments: Optional[List[dict]] = None,
    ) -> bool: ...


class SMTPProvider:
    def send(
        self, to: str, subject: str, body: str,
        sender: Optional[dict] = None, reply_to: Optional[dict] = None,
        attachments: Optional[List[dict]] = None,
    ) -> bool:
        return SMTPClient.send(to=to, subject=subject, body=body, sender=sender, reply_to=reply_to, attachments=attachments)


class EmailService:
    """Static-method facade so call sites don't need to construct/hold an
    instance — matches the rest of this codebase's CRUD/service class style."""

    _provider: EmailProvider = SMTPProvider()

    @staticmethod
    def is_configured() -> bool:
        return SMTPClient.is_configured()

    @classmethod
    def send_transactional(
        cls, to: str, subject: str, html: str,
        sender: Optional[dict] = None, reply_to: Optional[dict] = None,
    ) -> bool:
        return cls._provider.send(to, subject, html, sender=sender, reply_to=reply_to)

    @classmethod
    def send_campaign(
        cls, to: str, subject: str, html: str,
        sender: Optional[dict] = None, reply_to: Optional[dict] = None,
        attachments: Optional[List[dict]] = None,
    ) -> bool:
        return cls._provider.send(to, subject, html, sender=sender, reply_to=reply_to, attachments=attachments)

    @classmethod
    def send_automation_email(cls, to: str, subject: str, html: str) -> bool:
        return cls._provider.send(to, subject, html)

    @classmethod
    def send_test(cls, to: str, subject: str, html: str) -> bool:
        """Same send path as a real campaign/automation email — a test send
        should fail/succeed exactly like the real thing would."""
        return cls._provider.send(to, subject, html)

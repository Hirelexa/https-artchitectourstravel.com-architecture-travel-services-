"""Who the automated emails come from — one identity for the Trips and Tours
websites, the admin and the marketing platform (client decision 13/12/2026):

* every email is sent by SMTP (no Brevo), from info@artchitectours.com
  (``EMAIL_FROM``, default info@artchitectours.com; ``EMAIL_FROM_NAME``,
  default "Artchitectours"). ``SMTP_HOST`` / ``SMTP_USER`` / ``SMTP_PASS``
  must be the SMTP account of that mailbox, or the server may refuse the
  sender;
* replies go to info@artchitectours.com (``EMAIL_REPLY_TO``; no Reply-To
  header when it is the From address). A caller that sets its own sender or
  reply-to (e.g. a campaign) keeps it.
"""
from typing import Optional

from ..config import settings

DEFAULT_FROM = "info@artchitectours.com"
DEFAULT_FROM_NAME = "Artchitectours"


def from_email() -> str:
    return (settings.EMAIL_FROM or DEFAULT_FROM).strip()


def from_name() -> str:
    return (settings.EMAIL_FROM_NAME or DEFAULT_FROM_NAME).strip()


def sender() -> dict:
    return {"name": from_name(), "email": from_email()}


def reply_to(sent_from: Optional[str] = None) -> Optional[dict]:
    email = (settings.EMAIL_REPLY_TO if settings.EMAIL_REPLY_TO is not None else DEFAULT_FROM).strip()
    if not email or email.lower() == (sent_from or from_email()).lower():
        return None
    return {"email": email, "name": from_name()}


def with_defaults(sender_in: Optional[dict], reply_in: Optional[dict]) -> tuple:
    """(sender, reply_to) with the identity filled in where the caller left it out."""
    out = sender()
    if sender_in:
        out.update({k: v for k, v in sender_in.items() if v})
    return out, (reply_in if reply_in and reply_in.get("email") else reply_to(out["email"]))

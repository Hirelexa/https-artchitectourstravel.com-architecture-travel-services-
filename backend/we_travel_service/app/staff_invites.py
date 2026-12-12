"""cf261126 users (U5): invite Admin Portal users by email.

A Master User invites someone with a role (Master User / Staff User). The user
is created with a random password nobody knows (``invite_pending`` = True) and
receives a link to the admin panel's /accept-invite page.

The link carries a signed JWT (``type`` = "invite", 72 h). It also carries a
fingerprint of the user's current password hash, so it works once: setting the
password changes the hash, and so does re-sending the invitation, which makes
older links useless without storing anything else in the database.
"""
import hashlib
import html
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from . import models
from .config import settings
from .utils.security import hash_password

logger = logging.getLogger(__name__)

INVITE_TTL_HOURS = 72
INVITE_TOKEN_TYPE = "invite"
MIN_PASSWORD_LENGTH = 8

# Display names of the two permission levels (client feedback 26/11).
ROLE_LABELS = {"admin": "Master User", "staff": "Staff User"}


def role_value(role) -> str:
    value = (role.value if hasattr(role, "value") else str(role or "")).lower()
    return "staff" if value == "manager" else value


def unusable_password_hash() -> str:
    """bcrypt hash of a random secret that is never stored or shown, so the
    account can't be logged into until the invitation is accepted."""
    return hash_password(secrets.token_urlsafe(48))


def _fingerprint(hashed_password: Optional[str]) -> str:
    return hashlib.sha256((hashed_password or "").encode("utf-8")).hexdigest()[:24]


def create_invite_token(user: models.User) -> tuple[str, datetime]:
    expires_at = datetime.now(timezone.utc) + timedelta(hours=INVITE_TTL_HOURS)
    payload = {
        "sub": user.id,
        "type": INVITE_TOKEN_TYPE,
        "pwh": _fingerprint(user.hashed_password),
        "exp": expires_at,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM), expires_at


def user_from_invite_token(db: Session, token: str) -> models.User:
    """The invited user, or HTTP 400 if the link is invalid, expired or used."""
    invalid = HTTPException(status_code=400, detail="This invitation link is invalid or has expired.")
    try:
        payload = jwt.decode(token or "", settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        raise invalid
    if payload.get("type") != INVITE_TOKEN_TYPE or not payload.get("sub"):
        raise invalid
    user = db.query(models.User).filter(models.User.id == payload["sub"]).first()
    if not user or not user.is_active:
        raise invalid
    if payload.get("pwh") != _fingerprint(user.hashed_password):
        # The password was already set with this link, or a newer invite was sent.
        raise HTTPException(status_code=400, detail="This invitation link has already been used or was replaced by a newer one.")
    return user


def admin_panel_url(origin: Optional[str] = None) -> str:
    """Base URL of the admin panel for the link: ADMIN_PANEL_URL if set, else
    the Origin of the Master's request (the panel they are using), else
    CRM_ADMIN_URL / FRONTEND_URL."""
    for candidate in (
        os.getenv("ADMIN_PANEL_URL"),
        origin,
        os.getenv("CRM_ADMIN_URL"),
        os.getenv("FRONTEND_URL"),
        settings.FRONTEND_URL,
    ):
        if candidate and candidate.strip().lower().startswith(("http://", "https://")):
            from .public_urls import _problem

            if _problem(candidate.strip()) is None:  # QA 12/12 #1: no localhost outside dev
                return candidate.strip().rstrip("/")
    return ""


def invite_link(token: str, origin: Optional[str] = None) -> str:
    return f"{admin_panel_url(origin)}/accept-invite?token={token}"


def _invite_email(user: models.User, link: str, invited_by: Optional[str]) -> tuple[str, str]:
    from .email_templates import (
        BODY_FONT, COMPANY_NAME, MUTED, PALE, TEXT_DARK, WHITE,
        _band, _button, _footer_band, _logo_img, _serif_heading, _shell,
    )

    first_name = html.escape((user.first_name or user.full_name or "").split(" ")[0]) or "there"
    role_label = ROLE_LABELS.get(role_value(user.role), "Staff User")
    inviter = html.escape(invited_by) if invited_by else f"The {COMPANY_NAME} team"
    bands = _band(
        PALE,
        f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
          {_logo_img("blue", 26)}
        </td></tr></table>
        <div style="height:24px; line-height:24px;">&nbsp;</div>
        {_serif_heading(["You're invited to the", f"{COMPANY_NAME} admin panel"], size=26)}
        """,
        padding="48px 24px 40px",
    )
    bands += _band(
        WHITE,
        f"""
        <div style="font-family:{BODY_FONT}; font-size:15px; color:{TEXT_DARK}; text-align:center; line-height:160%;">
          <p style="margin:0;"><strong>Hi {first_name},</strong></p>
          <p style="margin:10px 0 0;">{inviter} has given you access to the {COMPANY_NAME}
          administration panel as <strong>{role_label}</strong>.</p>
          <p style="margin:10px 0 0; color:{MUTED}; font-size:14px;">Choose your password to activate your account.
          This link works once and expires in {INVITE_TTL_HOURS} hours.</p>
        </div>
        <div style="height:28px; line-height:28px;">&nbsp;</div>
        {_button("Set my password", link)}
        <div style="height:24px; line-height:24px;">&nbsp;</div>
        <div style="font-family:{BODY_FONT}; font-size:12px; color:{MUTED}; text-align:center; word-break:break-all;">
          If the button doesn't work, copy this address into your browser:<br>{html.escape(link)}
        </div>
        """,
        padding="40px 24px 48px",
    )
    bands += _footer_band()
    subject = f"Your invitation to the {COMPANY_NAME} admin panel"
    preheader = f"Set your password to access the {COMPANY_NAME} admin panel."
    return subject, _shell(preheader, bands)


def send_invite_email(user: models.User, link: str, invited_by: Optional[str] = None) -> bool:
    """True if the email was handed to SMTP; False when email isn't configured
    or the send failed (the caller then shows the link to the Master)."""
    from .services import EmailService

    try:
        subject, body = _invite_email(user, link, invited_by)
    except Exception:
        logger.exception("Could not build the invitation email for %s", user.email)
        return False
    return bool(EmailService._send(user.email, subject, body))

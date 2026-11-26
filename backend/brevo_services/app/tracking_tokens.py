"""Signed, opaque tokens for the public tracking/unsubscribe endpoints (plan
§6 / Step 9, and Step 14's unsubscribe links). No database lookup table is
needed for either — the token itself carries everything the endpoint needs
(self-contained), just cryptographically signed so it can't be forged or
edited client-side. Uses the same SECRET_KEY already used to sign this
service's JWTs (see utils/security.py).
"""
import re
from typing import Optional, Tuple

from itsdangerous import BadSignature, URLSafeSerializer

from .config import settings

_open_serializer = URLSafeSerializer(settings.SECRET_KEY, salt="brevo-tracking-open")
_click_serializer = URLSafeSerializer(settings.SECRET_KEY, salt="brevo-tracking-click")
_unsubscribe_serializer = URLSafeSerializer(settings.SECRET_KEY, salt="brevo-unsubscribe")


def make_open_token(recipient_id: str) -> str:
    return _open_serializer.dumps({"r": recipient_id})


def read_open_token(token: str) -> Optional[str]:
    try:
        data = _open_serializer.loads(token)
        return data.get("r")
    except BadSignature:
        return None


def make_click_token(recipient_id: str, url: str) -> str:
    return _click_serializer.dumps({"r": recipient_id, "u": url})


def read_click_token(token: str) -> Optional[Tuple[str, str]]:
    try:
        data = _click_serializer.loads(token)
        return data.get("r"), data.get("u")
    except BadSignature:
        return None


def make_unsubscribe_token(contact_id: str, campaign_id: Optional[str] = None) -> str:
    return _unsubscribe_serializer.dumps({"c": contact_id, "campaign": campaign_id})


def read_unsubscribe_token(token: str) -> Optional[dict]:
    try:
        return _unsubscribe_serializer.loads(token)
    except BadSignature:
        return None


_HREF_RE = re.compile(r'href=(["\'])(https?://[^"\']+)\1', re.IGNORECASE)


def instrument_email_html(html: str, recipient_id: str) -> str:
    """Rewrites every http(s) link through the click-tracking redirect and
    appends an open-tracking pixel. Only ever applied to campaign/automation
    sends (see email_service.py / services.py) — never to transactional
    email, which must never be blockable by tracking/unsubscribe machinery."""
    base = settings.APP_URL.rstrip("/") if settings.APP_URL else ""

    def _rewrite(match: "re.Match") -> str:
        quote, url = match.group(1), match.group(2)
        token = make_click_token(recipient_id, url)
        return f'href={quote}{base}/brevo/api/v1/tracking/click/{token}{quote}'

    html = _HREF_RE.sub(_rewrite, html)

    open_token = make_open_token(recipient_id)
    pixel = f'<img src="{base}/brevo/api/v1/tracking/open/{open_token}" width="1" height="1" alt="" style="display:none" />'
    if "</body>" in html.lower():
        idx = html.lower().rindex("</body>")
        html = html[:idx] + pixel + html[idx:]
    else:
        html = html + pixel
    return html


def unsubscribe_url(contact_id: str, campaign_id: "str | None" = None) -> str:
    """The real, signed one-click unsubscribe URL for a contact — what the
    builder's {{unsubscribe}} placeholder is replaced with."""
    base = settings.APP_URL.rstrip("/") if settings.APP_URL else ""
    token = make_unsubscribe_token(contact_id, campaign_id)
    return f"{base}/brevo/api/v1/public/unsubscribe/{token}"


def append_unsubscribe_footer(html: str, contact_id: str, campaign_id: "str | None" = None) -> str:
    """Appends a real, working unsubscribe link — used only by campaign and
    automation sends (plan Step 14). Never called for transactional email
    (OTP, booking, payment, invoice), which must stay unaffected by
    unsubscribe/marketing preferences entirely."""
    footer = (
        '<p style="margin-top:24px;font-size:11px;color:#888;text-align:center">'
        f'<a href="{unsubscribe_url(contact_id, campaign_id)}" style="color:#888">Unsubscribe</a>'
        "</p>"
    )
    if "</body>" in html.lower():
        idx = html.lower().rindex("</body>")
        return html[:idx] + footer + html[idx:]
    return html + footer


def public_url_warning() -> "str | None":
    """Tracking pixels, click redirects, unsubscribe links and locally stored
    images are all absolute URLs built from APP_URL. If it still points at
    localhost, every one of those links is broken for real recipients."""
    url = (settings.APP_URL or "").strip().lower()
    if not url or "localhost" in url or "127.0.0.1" in url or "0.0.0.0" in url:
        return (
            f"APP_URL is '{settings.APP_URL}'. Links, images, open/click tracking and "
            "unsubscribe links in marketing emails will NOT work for recipients. "
            "Set APP_URL to the public https URL of this API (e.g. https://api.example.com)."
        )
    return None


def warn_if_local_app_url() -> None:
    message = public_url_warning()
    if message:
        import logging
        banner = "!" * 78
        logging.getLogger("marketing").warning(message)
        print(f"\n{banner}\n[Marketing] WARNING: {message}\n{banner}\n")

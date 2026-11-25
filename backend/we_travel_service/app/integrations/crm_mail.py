"""Gmail / Outlook (Microsoft 365) mailboxes for the CRM (platform tests 25/11 §3.3).

Each staff user connects their own mailbox from Admin → Account → CRM Email
Settings (OAuth 2.0, authorization-code flow). The CRM then

* sends email to a contact from that mailbox (Gmail ``users.messages.send``,
  Microsoft Graph draft + ``send``), replies keep the provider thread;
* syncs the messages exchanged with a contact on demand (when the contact /
  opportunity "Messages" tab is opened) and, for mailboxes with "Email sync"
  on, periodically through the scheduler (``jobs.py``) — idempotent by the
  provider message id.

Tokens are stored encrypted (Fernet) and never returned to the browser; the
access token is refreshed before each call and the mailbox is marked
disconnected when the refresh token is revoked (``invalid_grant``).

Environment
-----------
GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET        Gmail OAuth client ("Web application")
MICROSOFT_CLIENT_ID / MICROSOFT_CLIENT_SECRET  Entra ID app registration
MICROSOFT_TENANT          "common" (default), "organizations" or the tenant id
CRM_OAUTH_REDIRECT_BASE   public base URL of this API (scheme://host[:port], no
                          /we-travel); default BACKEND_PUBLIC_URL, then APP_URL.
                          Redirect URI = <base>/we-travel/api/v1/portal/crm-email/oauth/<gmail|outlook>/callback
CRM_ADMIN_URL             admin site the callback returns to (default FRONTEND_URL)
CRM_TOKEN_KEY             encryption key for the stored tokens (any secret; default
                          derived from SECRET_KEY — changing it disconnects mailboxes)
CRM_MAIL_SYNC_DAYS        how far back the periodic sync looks (default 14)
CRM_MAIL_BODY_LIMIT       max characters stored per message body (default 100000)
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html as html_lib
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, getaddresses, make_msgid, parsedate_to_datetime
from typing import Any, Optional
from urllib.parse import urlencode

from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models
from ..config import settings

logger = logging.getLogger(__name__)

PROVIDERS = ("gmail", "outlook")
GMAIL_SCOPES = "https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/gmail.readonly"
OUTLOOK_SCOPES = "offline_access User.Read Mail.ReadWrite Mail.Send"
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE = "https://oauth2.googleapis.com/revoke"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
GRAPH = "https://graph.microsoft.com/v1.0"
GRAPH_PREFER = 'IdType="ImmutableId", outlook.body-content-type="text"'
GRAPH_SELECT = (
    "id,conversationId,internetMessageId,subject,bodyPreview,body,from,toRecipients,"
    "ccRecipients,sentDateTime,receivedDateTime,isRead,isDraft"
)
_ENC_PREFIX = "enc1:"


class MailError(Exception):
    status = 502


class MailNotConfigured(MailError):
    status = 503


class MailNotConnected(MailError):
    status = 409


class StateError(MailError):
    status = 400


# ───────────────────────────────────────────── configuration

def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def provider_configured(provider: str) -> bool:
    if provider == "gmail":
        return bool(_env("GOOGLE_CLIENT_ID") and _env("GOOGLE_CLIENT_SECRET"))
    if provider == "outlook":
        return bool(_env("MICROSOFT_CLIENT_ID") and _env("MICROSOFT_CLIENT_SECRET"))
    return False


def _tenant() -> str:
    return _env("MICROSOFT_TENANT", "common") or "common"


def _ms_auth_url() -> str:
    return f"https://login.microsoftonline.com/{_tenant()}/oauth2/v2.0/authorize"


def _ms_token_url() -> str:
    return f"https://login.microsoftonline.com/{_tenant()}/oauth2/v2.0/token"


def redirect_uri(provider: str) -> str:
    base = _env("CRM_OAUTH_REDIRECT_BASE") or _env("BACKEND_PUBLIC_URL") or _env("APP_URL") or settings.APP_URL
    base = base.rstrip("/")
    if base.endswith("/we-travel"):
        base = base[: -len("/we-travel")]
    return f"{base}/we-travel/api/v1/portal/crm-email/oauth/{provider}/callback"


def admin_url(path: str = "/account", **params) -> str:
    base = (_env("CRM_ADMIN_URL") or _env("FRONTEND_URL") or settings.FRONTEND_URL).rstrip("/")
    query = urlencode({k: v for k, v in params.items() if v is not None})
    return f"{base}{path}" + (f"?{query}" if query else "")


def _require_configured(provider: str) -> None:
    if provider not in PROVIDERS:
        raise MailError("Unknown provider. Use 'gmail' or 'outlook'.")
    if not provider_configured(provider):
        names = "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET" if provider == "gmail" else "MICROSOFT_CLIENT_ID and MICROSOFT_CLIENT_SECRET"
        label = "Gmail" if provider == "gmail" else "Outlook"
        raise MailNotConfigured(f"{label} OAuth is not configured. Add {names} to the server environment.")


# ───────────────────────────────────────────── token encryption

def _fernet():
    from cryptography.fernet import Fernet

    raw = _env("CRM_TOKEN_KEY") or settings.SECRET_KEY
    try:
        if len(raw) == 44:
            return Fernet(raw.encode())
    except Exception:  # noqa: BLE001 — not a Fernet key: derive one below
        pass
    key = base64.urlsafe_b64encode(hashlib.sha256(("crm-mail-tokens:" + raw).encode()).digest())
    return Fernet(key)


def encrypt(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    return _ENC_PREFIX + _fernet().encrypt(value.encode()).decode()


def decrypt(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    if not value.startswith(_ENC_PREFIX):
        return value  # stored before encryption existed; re-encrypted on the next refresh
    from cryptography.fernet import InvalidToken

    try:
        return _fernet().decrypt(value[len(_ENC_PREFIX):].encode()).decode()
    except InvalidToken:
        return None


# ───────────────────────────────────────────── signed OAuth state

def sign_state(user_id: str, provider: str, ttl: int = 900) -> str:
    body = json.dumps({"u": user_id, "p": provider, "e": int(time.time()) + ttl, "n": secrets.token_hex(6)},
                      separators=(",", ":")).encode()
    payload = base64.urlsafe_b64encode(body).decode().rstrip("=")
    sig = hmac.new(settings.SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_state(state: Optional[str], provider: str) -> str:
    """Returns the user id the flow was started for, or raises StateError."""
    try:
        payload, sig = (state or "").rsplit(".", 1)
    except ValueError:
        raise StateError("Invalid sign-in request")
    good = hmac.new(settings.SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(good, sig):
        raise StateError("Invalid sign-in request")
    try:
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (ValueError, TypeError):
        raise StateError("Invalid sign-in request")
    if data.get("p") != provider:
        raise StateError("Invalid sign-in request")
    if int(data.get("e") or 0) < time.time():
        raise StateError("The sign-in request expired — please try again")
    return str(data.get("u"))


# ───────────────────────────────────────────── HTTP (single seam, mocked in tests)

def _http(method: str, url: str, *, headers: Optional[dict] = None, params: Optional[dict] = None,
          data: Optional[dict] = None, json_body: Any = None, timeout: int = 20):
    """Returns (status_code, parsed JSON or text)."""
    import requests

    resp = requests.request(method, url, headers=headers, params=params, data=data, json=json_body, timeout=timeout)
    try:
        body = resp.json() if resp.content else None
    except ValueError:
        body = resp.text
    return resp.status_code, body


def _err_text(body) -> str:
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            return str(err.get("message") or err.get("code") or err)
        return str(body.get("error_description") or err or body)[:300]
    return str(body or "")[:300]


# ───────────────────────────────────────────── connect

def auth_url(provider: str, user_id: str) -> str:
    _require_configured(provider)
    state = sign_state(user_id, provider)
    if provider == "gmail":
        params = {
            "client_id": _env("GOOGLE_CLIENT_ID"),
            "redirect_uri": redirect_uri("gmail"),
            "response_type": "code",
            "scope": GMAIL_SCOPES,
            "access_type": "offline",
            "include_granted_scopes": "true",
            "prompt": "consent",
            "state": state,
        }
        return f"{GOOGLE_AUTH}?{urlencode(params)}"
    params = {
        "client_id": _env("MICROSOFT_CLIENT_ID"),
        "redirect_uri": redirect_uri("outlook"),
        "response_type": "code",
        "response_mode": "query",
        "scope": OUTLOOK_SCOPES,
        "prompt": "select_account",
        "state": state,
    }
    return f"{_ms_auth_url()}?{urlencode(params)}"


def _token_request(provider: str, form: dict) -> dict:
    if provider == "gmail":
        form = {**form, "client_id": _env("GOOGLE_CLIENT_ID"), "client_secret": _env("GOOGLE_CLIENT_SECRET")}
        status, body = _http("POST", GOOGLE_TOKEN, data=form)
    else:
        form = {**form, "client_id": _env("MICROSOFT_CLIENT_ID"), "client_secret": _env("MICROSOFT_CLIENT_SECRET"),
                "scope": OUTLOOK_SCOPES}
        status, body = _http("POST", _ms_token_url(), data=form)
    if status != 200 or not isinstance(body, dict) or not body.get("access_token"):
        err = MailError(f"Token request failed: {_err_text(body)}")
        err.oauth_error = body.get("error") if isinstance(body, dict) else None
        raise err
    return body


def _mailbox_address(provider: str, access_token: str) -> Optional[str]:
    headers = {"Authorization": f"Bearer {access_token}"}
    if provider == "gmail":
        status, body = _http("GET", f"{GMAIL_API}/profile", headers=headers)
        return body.get("emailAddress") if status == 200 and isinstance(body, dict) else None
    status, body = _http("GET", f"{GRAPH}/me", headers=headers, params={"$select": "mail,userPrincipalName"})
    if status == 200 and isinstance(body, dict):
        return body.get("mail") or body.get("userPrincipalName")
    return None


def _apply_tokens(row: models.CRMEmailSettings, tokens: dict) -> None:
    row.access_token = encrypt(tokens.get("access_token"))
    if tokens.get("refresh_token"):
        row.refresh_token = encrypt(tokens["refresh_token"])
    expires_in = int(tokens.get("expires_in") or 3600)
    row.token_expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)


def _settings_row(db: Session, user_id: str) -> models.CRMEmailSettings:
    row = db.query(models.CRMEmailSettings).filter(models.CRMEmailSettings.user_id == user_id).first()
    if row is None:
        row = models.CRMEmailSettings(user_id=user_id, is_connected=False, sync_enabled=False)
        db.add(row)
        db.flush()
    return row


def complete_connect(db: Session, provider: str, code: str, state: str) -> models.CRMEmailSettings:
    """OAuth callback: verify state, exchange the code, store encrypted tokens."""
    _require_configured(provider)
    user_id = verify_state(state, provider)
    if not db.query(models.User).filter(models.User.id == user_id).first():
        raise StateError("Invalid sign-in request")
    tokens = _token_request(provider, {
        "code": code, "redirect_uri": redirect_uri(provider), "grant_type": "authorization_code",
    })
    if not tokens.get("refresh_token"):
        raise MailError("The provider did not return a refresh token — remove the app's access in your account and connect again")
    address = _mailbox_address(provider, tokens["access_token"])
    if not address:
        raise MailError("Could not read the mailbox address")
    row = _settings_row(db, user_id)
    row.provider = provider
    row.email_address = address
    _apply_tokens(row, tokens)
    row.is_connected = True
    row.sync_enabled = True
    row.last_error = None
    db.commit()
    db.refresh(row)
    return row


def disconnect(db: Session, user_id: str) -> Optional[models.CRMEmailSettings]:
    row = db.query(models.CRMEmailSettings).filter(models.CRMEmailSettings.user_id == user_id).first()
    if row is None:
        return None
    if row.provider == "gmail" and row.refresh_token:
        try:  # best effort: revoke the grant at Google too
            _http("POST", GOOGLE_REVOKE, data={"token": decrypt(row.refresh_token) or ""}, timeout=8)
        except Exception:  # noqa: BLE001
            pass
    row.is_connected = False
    row.sync_enabled = False
    row.access_token = None
    row.refresh_token = None
    row.token_expires_at = None
    row.provider = None
    row.email_address = None
    row.last_error = None
    db.commit()
    db.refresh(row)
    return row


# ───────────────────────────────────────────── access tokens

def _mark_disconnected(db: Session, row: models.CRMEmailSettings, reason: str) -> None:
    row.is_connected = False
    row.access_token = None
    row.refresh_token = None
    row.token_expires_at = None
    row.last_error = reason
    db.commit()


def access_token(db: Session, row: models.CRMEmailSettings, force_refresh: bool = False) -> str:
    if row is None or not row.is_connected or row.provider not in PROVIDERS:
        raise MailNotConnected("Connect your Gmail or Outlook mailbox in Account → CRM Email Settings first")
    token = decrypt(row.access_token)
    exp = row.token_expires_at
    if exp is not None and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    fresh = token and exp is not None and exp - timedelta(seconds=120) > datetime.now(timezone.utc)
    if fresh and not force_refresh:
        return token
    refresh = decrypt(row.refresh_token)
    if not refresh:
        _mark_disconnected(db, row, "The mailbox connection was lost — connect it again")
        raise MailNotConnected("The mailbox connection was lost — connect it again in Account → CRM Email Settings")
    _require_configured(row.provider)
    try:
        tokens = _token_request(row.provider, {"refresh_token": refresh, "grant_type": "refresh_token"})
    except MailError as exc:
        if getattr(exc, "oauth_error", None) in ("invalid_grant", "unauthorized_client", "invalid_client"):
            _mark_disconnected(db, row, "Access was revoked or expired — connect the mailbox again")
            raise MailNotConnected("Access to the mailbox was revoked or expired — connect it again in Account → CRM Email Settings")
        row.last_error = str(exc)[:500]
        db.commit()
        raise
    _apply_tokens(row, tokens)
    row.last_error = None
    db.commit()
    return tokens["access_token"]


def _api(db: Session, row: models.CRMEmailSettings, method: str, url: str, *, extra_headers: Optional[dict] = None,
         params: Optional[dict] = None, json_body: Any = None, ok=(200, 201, 202, 204)):
    token = access_token(db, row)
    headers = {"Authorization": f"Bearer {token}", **(extra_headers or {})}
    status, body = _http(method, url, headers=headers, params=params, json_body=json_body)
    if status == 401:
        token = access_token(db, row, force_refresh=True)
        headers["Authorization"] = f"Bearer {token}"
        status, body = _http(method, url, headers=headers, params=params, json_body=json_body)
    if status not in ok:
        raise MailError(f"{'Gmail' if row.provider == 'gmail' else 'Outlook'} error {status}: {_err_text(body)}")
    return body


# ───────────────────────────────────────────── message parsing / storage

def _limit(text: Optional[str]) -> Optional[str]:
    if text is None:
        return None
    limit = int(_env("CRM_MAIL_BODY_LIMIT", "100000") or 100000)
    return text[:limit]


def _addresses(value: Optional[str]) -> list:
    return [a.strip().lower() for _n, a in getaddresses([value or ""]) if a and "@" in a]


def _html_to_text(html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", "", html or "")
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    return html_lib.unescape(text).strip()


def _b64url_decode(data: str) -> str:
    raw = base64.urlsafe_b64decode((data or "") + "=" * (-len(data or "") % 4))
    return raw.decode("utf-8", errors="replace")


def parse_gmail(msg: dict, mailbox: str) -> dict:
    payload = msg.get("payload") or {}
    headers = {h.get("name", "").lower(): h.get("value", "") for h in payload.get("headers") or []}
    texts, htmls = [], []

    def walk(part):
        mime = (part.get("mimeType") or "").lower()
        data = (part.get("body") or {}).get("data")
        if data and mime == "text/plain":
            texts.append(_b64url_decode(data))
        elif data and mime == "text/html":
            htmls.append(_b64url_decode(data))
        for sub in part.get("parts") or []:
            walk(sub)

    walk(payload)
    sent_at = None
    if headers.get("date"):
        try:
            sent_at = parsedate_to_datetime(headers["date"])
        except (TypeError, ValueError):
            sent_at = None
    if sent_at is None and msg.get("internalDate"):
        sent_at = datetime.fromtimestamp(int(msg["internalDate"]) / 1000, tz=timezone.utc)
    labels = msg.get("labelIds") or []
    sender = (_addresses(headers.get("from")) or [""])[0]
    html = "\n".join(htmls) or None
    return {
        "provider_message_id": msg.get("id"),
        "thread_id": msg.get("threadId"),
        "internet_message_id": headers.get("message-id"),
        "from_address": sender,
        "to": _addresses(headers.get("to")),
        "cc": _addresses(headers.get("cc")),
        "subject": headers.get("subject"),
        "snippet": html_lib.unescape(msg.get("snippet") or ""),
        "body_text": "\n".join(texts) or (_html_to_text(html) if html else None),
        "body_html": html,
        "sent_at": sent_at,
        "direction": "out" if ("SENT" in labels or sender == (mailbox or "").lower()) else "in",
        "is_read": "UNREAD" not in labels,
        "is_draft": "DRAFT" in labels,
    }


def parse_graph(msg: dict, mailbox: str) -> dict:
    def addr(obj):
        return ((obj or {}).get("emailAddress") or {}).get("address", "").strip().lower()

    sender = addr(msg.get("from"))
    when = msg.get("sentDateTime") or msg.get("receivedDateTime")
    sent_at = None
    if when:
        try:
            sent_at = datetime.fromisoformat(when.replace("Z", "+00:00"))
        except ValueError:
            sent_at = None
    body = msg.get("body") or {}
    content = body.get("content") or ""
    is_html = (body.get("contentType") or "").lower() == "html"
    return {
        "provider_message_id": msg.get("id"),
        "thread_id": msg.get("conversationId"),
        "internet_message_id": msg.get("internetMessageId"),
        "from_address": sender,
        "to": [a for a in (addr(r) for r in msg.get("toRecipients") or []) if a],
        "cc": [a for a in (addr(r) for r in msg.get("ccRecipients") or []) if a],
        "subject": msg.get("subject"),
        "snippet": msg.get("bodyPreview"),
        "body_text": _html_to_text(content) if is_html else content,
        "body_html": content if is_html else None,
        "sent_at": sent_at,
        "direction": "out" if sender == (mailbox or "").lower() else "in",
        "is_read": bool(msg.get("isRead", True)),
        "is_draft": bool(msg.get("isDraft")),
    }


def _contacts_for(db: Session, addresses: list) -> list:
    addresses = [a for a in {x.lower() for x in addresses if x}]
    if not addresses:
        return []
    return db.query(models.Contact).filter(func.lower(models.Contact.email).in_(addresses)).all()


def store_message(db: Session, row: models.CRMEmailSettings, parsed: dict, contact_id: Optional[str] = None,
                  opportunity_id: Optional[str] = None) -> tuple:
    """Upsert by (owner, provider, provider message id). Returns (message, created)."""
    existing = (
        db.query(models.CRMEmailMessage)
        .filter(
            models.CRMEmailMessage.owner_user_id == row.user_id,
            models.CRMEmailMessage.provider == row.provider,
            models.CRMEmailMessage.provider_message_id == parsed["provider_message_id"],
        )
        .first()
    )
    if existing is not None:
        changed = False
        if contact_id and not existing.contact_id:
            existing.contact_id, changed = contact_id, True
        if opportunity_id and not existing.opportunity_id:
            existing.opportunity_id, changed = opportunity_id, True
        if parsed.get("is_read") is not None and existing.is_read != parsed["is_read"]:
            existing.is_read, changed = parsed["is_read"], True
        if changed:
            db.flush()
        return existing, False
    msg = models.CRMEmailMessage(
        owner_user_id=row.user_id,
        provider=row.provider,
        provider_message_id=parsed["provider_message_id"],
        thread_id=parsed.get("thread_id"),
        internet_message_id=parsed.get("internet_message_id"),
        contact_id=contact_id,
        opportunity_id=opportunity_id,
        direction=parsed.get("direction") or "in",
        from_address=parsed.get("from_address"),
        to_addresses=", ".join(parsed.get("to") or []),
        cc_addresses=", ".join(parsed.get("cc") or []) or None,
        subject=_limit(parsed.get("subject")),
        snippet=(parsed.get("snippet") or "")[:500] or None,
        body_text=_limit(parsed.get("body_text")),
        body_html=_limit(parsed.get("body_html")),
        sent_at=parsed.get("sent_at"),
        is_read=bool(parsed.get("is_read", True)),
    )
    db.add(msg)
    db.flush()
    return msg, True


def _list_ids_gmail(db, row, query: str, limit: int) -> list:
    body = _api(db, row, "GET", f"{GMAIL_API}/messages", params={"q": query, "maxResults": limit})
    return [m.get("id") for m in (body or {}).get("messages") or [] if m.get("id")]


def _known_ids(db: Session, row: models.CRMEmailSettings, ids: list) -> set:
    if not ids:
        return set()
    return {
        r[0] for r in db.query(models.CRMEmailMessage.provider_message_id).filter(
            models.CRMEmailMessage.owner_user_id == row.user_id,
            models.CRMEmailMessage.provider == row.provider,
            models.CRMEmailMessage.provider_message_id.in_(ids),
        ).all()
    }


def _fetch_gmail(db, row, ids: list) -> list:
    out = []
    for mid in ids:
        msg = _api(db, row, "GET", f"{GMAIL_API}/messages/{mid}", params={"format": "full"})
        out.append(parse_gmail(msg or {}, row.email_address))
    return out


def _graph_messages(db, row, params: dict) -> list:
    body = _api(db, row, "GET", f"{GRAPH}/me/messages", params=params, extra_headers={"Prefer": GRAPH_PREFER})
    return [parse_graph(m, row.email_address) for m in (body or {}).get("value") or []]


def sync_contact(db: Session, row: models.CRMEmailSettings, contact: models.Contact,
                 opportunity_id: Optional[str] = None, limit: int = 25) -> int:
    """Pull the latest messages to/from the contact's address. Returns how many were new."""
    email = (contact.email or "").strip().lower()
    if not email:
        return 0
    if row.provider == "gmail":
        ids = _list_ids_gmail(db, row, f"from:{email} OR to:{email} OR cc:{email}", limit)
        known = _known_ids(db, row, ids)
        parsed = _fetch_gmail(db, row, [i for i in ids if i not in known])
        # refresh read flags of known ones cheaply: not needed for the timeline
    else:
        parsed = _graph_messages(db, row, {"$search": f'"participants:{email}"', "$top": limit, "$select": GRAPH_SELECT})
    new = 0
    for p in parsed:
        if p.get("is_draft") or not p.get("provider_message_id"):
            continue
        participants = {p.get("from_address"), *(p.get("to") or []), *(p.get("cc") or [])}
        if email not in participants:
            continue  # search matched something else (e.g. the address in the body)
        _msg, created = store_message(db, row, p, contact_id=contact.id, opportunity_id=opportunity_id)
        new += int(created)
    row.last_synced_at = datetime.now(timezone.utc)
    db.commit()
    return new


def sync_mailbox(db: Session, row: models.CRMEmailSettings, days: Optional[int] = None, limit: int = 50) -> dict:
    """Recent messages of the mailbox that involve a CRM contact (scheduled job / "Sync now")."""
    days = days or int(_env("CRM_MAIL_SYNC_DAYS", "14") or 14)
    if row.provider == "gmail":
        ids = _list_ids_gmail(db, row, f"newer_than:{days}d", limit)
        known = _known_ids(db, row, ids)
        parsed = _fetch_gmail(db, row, [i for i in ids if i not in known])
    else:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        parsed = _graph_messages(db, row, {
            "$filter": f"receivedDateTime ge {since}", "$orderby": "receivedDateTime desc",
            "$top": limit, "$select": GRAPH_SELECT,
        })
    mailbox = (row.email_address or "").lower()
    new = matched = 0
    for p in parsed:
        if p.get("is_draft") or not p.get("provider_message_id"):
            continue
        others = [a for a in [p.get("from_address"), *(p.get("to") or []), *(p.get("cc") or [])] if a and a != mailbox]
        contacts = _contacts_for(db, others)
        if not contacts:
            continue
        matched += 1
        _msg, created = store_message(db, row, p, contact_id=contacts[0].id)
        new += int(created)
    row.last_synced_at = datetime.now(timezone.utc)
    db.commit()
    return {"matched": matched, "new": new}


def sync_all_mailboxes(db: Session) -> dict:
    """Scheduled job: every connected mailbox with "Email sync" on."""
    rows = (
        db.query(models.CRMEmailSettings)
        .filter(models.CRMEmailSettings.is_connected.is_(True), models.CRMEmailSettings.sync_enabled.is_(True))
        .all()
    )
    out = {"mailboxes": 0, "new": 0, "errors": 0}
    for row in rows:
        try:
            res = sync_mailbox(db, row)
            out["mailboxes"] += 1
            out["new"] += res["new"]
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            out["errors"] += 1
            logger.warning("CRM mail sync failed for user %s: %s", row.user_id, exc)
            try:
                if row.is_connected:
                    row.last_error = str(exc)[:500]
                    db.commit()
            except Exception:  # noqa: BLE001
                db.rollback()
    return out


# ───────────────────────────────────────────── sending

def _html_body(text: str) -> str:
    return "<div style=\"font-family:Arial,sans-serif;font-size:14px;line-height:1.5\">" + \
        html_lib.escape(text or "").replace("\n", "<br>") + "</div>"


def build_gmail_raw(sender: str, sender_name: Optional[str], to: str, to_name: Optional[str], subject: str, body: str,
                    in_reply_to: Optional[str] = None, references: Optional[str] = None) -> tuple:
    msg = EmailMessage()
    msg["From"] = formataddr((sender_name or "", sender)) if sender_name else sender
    msg["To"] = formataddr((to_name or "", to)) if to_name else to
    msg["Subject"] = subject
    message_id = make_msgid(domain=(sender.split("@")[-1] if "@" in sender else None))
    msg["Message-ID"] = message_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = (references + " " if references else "") + in_reply_to
    msg.set_content(body or "", charset="utf-8")
    msg.add_alternative(_html_body(body), subtype="html", charset="utf-8")
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    return raw, message_id


def send_email(db: Session, user: models.User, contact: models.Contact, subject: str, body: str,
               opportunity_id: Optional[str] = None, reply_to: Optional[models.CRMEmailMessage] = None):
    row = db.query(models.CRMEmailSettings).filter(models.CRMEmailSettings.user_id == user.id).first()
    if row is None or not row.is_connected:
        raise MailNotConnected("Connect your Gmail or Outlook mailbox in Account → CRM Email Settings first")
    to = (contact.email or "").strip()
    if not to:
        raise MailError("This contact has no email address")
    subject = (subject or "").strip() or "(no subject)"
    name = (user.full_name or "").strip() or None
    to_name = f"{contact.first_name or ''} {contact.last_name or ''}".strip() or None
    same_provider_reply = reply_to if (reply_to is not None and reply_to.owner_user_id == user.id and reply_to.provider == row.provider) else None
    now = datetime.now(timezone.utc)
    if row.provider == "gmail":
        raw, message_id = build_gmail_raw(
            row.email_address, name, to, to_name, subject, body,
            in_reply_to=(reply_to.internet_message_id if reply_to is not None else None),
        )
        payload = {"raw": raw}
        if same_provider_reply is not None and same_provider_reply.thread_id:
            payload["threadId"] = same_provider_reply.thread_id
        res = _api(db, row, "POST", f"{GMAIL_API}/messages/send", json_body=payload)
        parsed = {
            "provider_message_id": (res or {}).get("id") or f"local-{secrets.token_hex(8)}",
            "thread_id": (res or {}).get("threadId"),
            "internet_message_id": message_id,
        }
    else:
        if same_provider_reply is not None:
            draft = _api(db, row, "POST", f"{GRAPH}/me/messages/{same_provider_reply.provider_message_id}/createReply",
                         json_body={"comment": body}, extra_headers={"Prefer": GRAPH_PREFER})
        else:
            draft = _api(db, row, "POST", f"{GRAPH}/me/messages", extra_headers={"Prefer": 'IdType="ImmutableId"'}, json_body={
                "subject": subject,
                "body": {"contentType": "HTML", "content": _html_body(body)},
                "toRecipients": [{"emailAddress": {"address": to, **({"name": to_name} if to_name else {})}}],
            })
        draft_id = (draft or {}).get("id")
        if not draft_id:
            raise MailError("Outlook did not create the message")
        _api(db, row, "POST", f"{GRAPH}/me/messages/{draft_id}/send", extra_headers={"Prefer": 'IdType="ImmutableId"'})
        parsed = {
            "provider_message_id": draft_id,
            "thread_id": (draft or {}).get("conversationId"),
            "internet_message_id": (draft or {}).get("internetMessageId"),
        }
    parsed.update({
        "from_address": (row.email_address or "").lower(),
        "to": [to.lower()],
        "cc": [],
        "subject": subject,
        "snippet": (body or "")[:200],
        "body_text": body,
        "body_html": _html_body(body),
        "sent_at": now,
        "direction": "out",
        "is_read": True,
    })
    msg, _created = store_message(db, row, parsed, contact_id=contact.id, opportunity_id=opportunity_id)
    db.commit()
    db.refresh(msg)
    return msg

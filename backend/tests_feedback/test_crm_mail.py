"""Platform tests 25/11 §3.3 — Gmail / Outlook CRM mailboxes with the provider
HTTP calls mocked (no Google / Microsoft account needed).

Covers: authorization URL (redirect URI, scopes, signed state), callback
success → encrypted tokens, callback errors → redirect back to the admin,
token refresh + invalid_grant, Gmail and Graph send payloads, and sync
idempotency.

Runs with pytest (``python -m pytest backend/tests_feedback/test_crm_mail.py``)
or standalone (``python backend/tests_feedback/test_crm_mail.py``). Uses an
in-memory SQLite database, so no PostgreSQL is needed.
"""
import base64
import email
import email.policy
import os
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from backend.we_travel_service.app import models, schemas  # noqa: E402
from backend.we_travel_service.app.integrations import crm_mail  # noqa: E402

ENV_KEYS = (
    "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "MICROSOFT_CLIENT_ID", "MICROSOFT_CLIENT_SECRET",
    "MICROSOFT_TENANT", "CRM_OAUTH_REDIRECT_BASE", "BACKEND_PUBLIC_URL", "APP_URL", "CRM_ADMIN_URL",
    "FRONTEND_URL", "CRM_TOKEN_KEY",
)


# ───────────────────────────────────────────── helpers

class FakeHTTP:
    """Stands in for crm_mail._http: first matching (method, url substring) wins."""

    def __init__(self, routes):
        self.routes = list(routes)
        self.calls = []

    def __call__(self, method, url, *, headers=None, params=None, data=None, json_body=None, timeout=20):
        self.calls.append({"method": method, "url": url, "headers": headers or {}, "params": params or {},
                           "data": data or {}, "json": json_body})
        for m, frag, resp in self.routes:
            if m == method and frag in url:
                return resp(self.calls[-1]) if callable(resp) else resp
        raise AssertionError(f"unexpected HTTP call {method} {url}")

    def find(self, method, frag):
        return [c for c in self.calls if c["method"] == method and frag in c["url"]]


class Env:
    def __init__(self, **values):
        self.values = values
        self.saved = {}

    def __enter__(self):
        for k in ENV_KEYS:
            self.saved[k] = os.environ.pop(k, None)
        os.environ.update({k: v for k, v in self.values.items() if v is not None})
        return self

    def __exit__(self, *exc):
        for k in ENV_KEYS:
            os.environ.pop(k, None)
            if self.saved.get(k) is not None:
                os.environ[k] = self.saved[k]


GMAIL_ENV = dict(GOOGLE_CLIENT_ID="g-client", GOOGLE_CLIENT_SECRET="g-secret",
                 CRM_OAUTH_REDIRECT_BASE="https://api.example.com", CRM_ADMIN_URL="https://admin.example.com")
MS_ENV = dict(MICROSOFT_CLIENT_ID="ms-client", MICROSOFT_CLIENT_SECRET="ms-secret", MICROSOFT_TENANT="contoso.onmicrosoft.com",
              CRM_OAUTH_REDIRECT_BASE="https://api.example.com/", CRM_ADMIN_URL="https://admin.example.com")


def make_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _attach(dbapi_conn, _rec):
        dbapi_conn.execute("ATTACH DATABASE ':memory:' AS we_travel")

    tables = [models.User.__table__, models.Contact.__table__, models.CRMEmailSettings.__table__,
              models.CRMEmailMessage.__table__]
    models.Base.metadata.create_all(engine, tables=tables)
    db = sessionmaker(bind=engine)()
    user = models.User(id="u1", email="agent@artchitectours.com", full_name="Agent Smith", role=models.UserRole.STAFF, is_active=True)
    contact = models.Contact(id="c1", first_name="Jane", last_name="Doe", email="jane@example.com")
    db.add_all([user, contact])
    db.commit()
    return db, user, contact


def connected_row(db, provider, address="agent@artchitectours.com", expires_in=3600):
    row = models.CRMEmailSettings(
        user_id="u1", provider=provider, email_address=address, is_connected=True, sync_enabled=True,
        access_token=crm_mail.encrypt("AT-1"), refresh_token=crm_mail.encrypt("RT-1"),
        token_expires_at=datetime.now(timezone.utc) + timedelta(seconds=expires_in),
    )
    db.add(row)
    db.commit()
    return row


def b64(s):
    return base64.urlsafe_b64encode(s.encode()).decode()


def with_fake(fake, fn):
    original = crm_mail._http
    crm_mail._http = fake
    try:
        return fn()
    finally:
        crm_mail._http = original


# ───────────────────────────────────────────── authorization URL + state

def test_gmail_auth_url_redirect_scopes_and_signed_state():
    with Env(**GMAIL_ENV):
        url = crm_mail.auth_url("gmail", "u1")
        q = parse_qs(urlparse(url).query)
        assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
        assert q["redirect_uri"] == ["https://api.example.com/we-travel/api/v1/portal/crm-email/oauth/gmail/callback"]
        scopes = q["scope"][0].split()
        assert "https://www.googleapis.com/auth/gmail.send" in scopes
        assert "https://www.googleapis.com/auth/gmail.readonly" in scopes
        assert q["access_type"] == ["offline"] and q["prompt"] == ["consent"]
        state = q["state"][0]
        assert state != "u1" and crm_mail.verify_state(state, "gmail") == "u1"
        for bad in (state[:-1] + ("0" if state[-1] != "0" else "1"), "u1", "", state.replace(".", "x")):
            try:
                crm_mail.verify_state(bad, "gmail")
                raise AssertionError("tampered state accepted")
            except crm_mail.StateError:
                pass
        try:
            crm_mail.verify_state(state, "outlook")
            raise AssertionError("state reused for another provider")
        except crm_mail.StateError:
            pass


def test_state_expires():
    state = crm_mail.sign_state("u1", "gmail", ttl=-1)
    try:
        crm_mail.verify_state(state, "gmail")
        raise AssertionError("expired state accepted")
    except crm_mail.StateError as exc:
        assert "expired" in str(exc)


def test_outlook_auth_url_tenant_and_scopes():
    with Env(**MS_ENV):
        url = crm_mail.auth_url("outlook", "u1")
        parsed = urlparse(url)
        q = parse_qs(parsed.query)
        assert parsed.netloc == "login.microsoftonline.com"
        assert parsed.path == "/contoso.onmicrosoft.com/oauth2/v2.0/authorize"
        assert set(q["scope"][0].split()) == {"offline_access", "User.Read", "Mail.ReadWrite", "Mail.Send"}
        assert q["redirect_uri"] == ["https://api.example.com/we-travel/api/v1/portal/crm-email/oauth/outlook/callback"]
        assert crm_mail.verify_state(q["state"][0], "outlook") == "u1"


def test_redirect_uri_defaults_and_not_configured():
    with Env(APP_URL="https://3-111-170-250.sslip.io"):
        assert crm_mail.redirect_uri("gmail") == "https://3-111-170-250.sslip.io/we-travel/api/v1/portal/crm-email/oauth/gmail/callback"
        try:
            crm_mail.auth_url("gmail", "u1")
            raise AssertionError("expected MailNotConfigured")
        except crm_mail.MailNotConfigured as exc:
            assert exc.status == 503
    with Env(BACKEND_PUBLIC_URL="https://api.artchitectours.com/we-travel", APP_URL="http://ignored"):
        assert crm_mail.redirect_uri("outlook") == "https://api.artchitectours.com/we-travel/api/v1/portal/crm-email/oauth/outlook/callback"


# ───────────────────────────────────────────── callback

def test_gmail_callback_stores_encrypted_tokens():
    db, _user, _contact = make_db()
    fake = FakeHTTP([
        ("POST", "oauth2.googleapis.com/token", (200, {"access_token": "ya29.ACCESS", "refresh_token": "1//REFRESH", "expires_in": 3599})),
        ("GET", "/gmail/v1/users/me/profile", (200, {"emailAddress": "agent@artchitectours.com"})),
    ])
    with Env(**GMAIL_ENV):
        state = crm_mail.sign_state("u1", "gmail")
        row = with_fake(fake, lambda: crm_mail.complete_connect(db, "gmail", "AUTH-CODE", state))
    token_call = fake.find("POST", "oauth2.googleapis.com/token")[0]["data"]
    assert token_call["code"] == "AUTH-CODE" and token_call["grant_type"] == "authorization_code"
    assert token_call["client_secret"] == "g-secret"
    assert token_call["redirect_uri"].endswith("/we-travel/api/v1/portal/crm-email/oauth/gmail/callback")
    assert row.is_connected and row.provider == "gmail" and row.email_address == "agent@artchitectours.com"
    assert row.access_token.startswith("enc1:") and "ya29" not in row.access_token
    assert row.refresh_token.startswith("enc1:") and "REFRESH" not in row.refresh_token
    assert crm_mail.decrypt(row.access_token) == "ya29.ACCESS" and crm_mail.decrypt(row.refresh_token) == "1//REFRESH"
    out = schemas.CRMEmailSettingsResponse.model_validate(row).model_dump()
    assert "access_token" not in out and "refresh_token" not in out


def test_callback_errors_redirect_back_to_admin():
    from backend.we_travel_service.app.routers.v1 import portal

    db, _user, _contact = make_db()
    with Env(**GMAIL_ENV):
        r = portal.crm_oauth_callback("gmail", code=None, state=None, error="access_denied", error_description=None, db=db)
        loc = r.headers["location"]
        assert r.status_code in (302, 307) and loc.startswith("https://admin.example.com/account?")
        q = parse_qs(urlparse(loc).query)
        assert q["crm"] == ["error"] and "not granted" in q["reason"][0]
        r = portal.crm_oauth_callback("gmail", code="X", state="forged.state", error=None, error_description=None, db=db)
        assert parse_qs(urlparse(r.headers["location"]).query)["crm"] == ["error"]
        r = portal.crm_oauth_callback("gmail", code=None, state=None, error=None, error_description=None, db=db)
        assert parse_qs(urlparse(r.headers["location"]).query)["crm"] == ["error"]
        assert db.query(models.CRMEmailSettings).filter_by(is_connected=True).count() == 0


def test_settings_update_ignores_tokens_from_client():
    data = schemas.CRMEmailSettingsUpdate(**{"access_token": "evil", "refresh_token": "evil", "is_connected": True,
                                             "provider": "gmail", "sync_enabled": False})
    assert data.model_dump(exclude_none=True) == {"sync_enabled": False}


# ───────────────────────────────────────────── refresh

def test_refresh_before_call_and_invalid_grant_disconnects():
    db, _user, _contact = make_db()
    row = connected_row(db, "outlook", expires_in=-10)
    fake = FakeHTTP([
        ("POST", "/oauth2/v2.0/token", (200, {"access_token": "AT-2", "refresh_token": "RT-2", "expires_in": 3600})),
    ])
    with Env(**MS_ENV):
        token = with_fake(fake, lambda: crm_mail.access_token(db, row))
    sent = fake.find("POST", "/oauth2/v2.0/token")[0]
    assert "contoso.onmicrosoft.com" in sent["url"]
    assert sent["data"]["grant_type"] == "refresh_token" and sent["data"]["refresh_token"] == "RT-1"
    assert token == "AT-2" and crm_mail.decrypt(row.access_token) == "AT-2" and crm_mail.decrypt(row.refresh_token) == "RT-2"
    exp = row.token_expires_at if row.token_expires_at.tzinfo else row.token_expires_at.replace(tzinfo=timezone.utc)
    assert exp > datetime.now(timezone.utc) + timedelta(minutes=50)
    # a valid token is reused without calling the provider
    fake2 = FakeHTTP([])
    with Env(**MS_ENV):
        assert with_fake(fake2, lambda: crm_mail.access_token(db, row)) == "AT-2"
    assert fake2.calls == []
    # revoked grant → mailbox marked disconnected
    row.token_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    fake3 = FakeHTTP([("POST", "/oauth2/v2.0/token", (400, {"error": "invalid_grant", "error_description": "AADSTS70008: expired"}))])
    with Env(**MS_ENV):
        try:
            with_fake(fake3, lambda: crm_mail.access_token(db, row))
            raise AssertionError("expected MailNotConnected")
        except crm_mail.MailNotConnected:
            pass
    db.refresh(row)
    assert not row.is_connected and row.access_token is None and row.refresh_token is None and row.last_error


# ───────────────────────────────────────────── send

def test_send_gmail_raw_message_and_reply_threading():
    db, user, contact = make_db()
    connected_row(db, "gmail")
    fake = FakeHTTP([
        ("POST", "/gmail/v1/users/me/messages/send", lambda call: (200, {"id": f"gm-{len(call['url'])}-{time.time_ns()}", "threadId": "th-1"})),
    ])
    subject = "Réservation – Japon 2027 ✈"
    body = "Bonjour Jane,\nVoici le programme.\nÀ bientôt"
    with Env(**GMAIL_ENV):
        msg = with_fake(fake, lambda: crm_mail.send_email(db, user, contact, subject, body, opportunity_id="opp-1"))
    call = fake.find("POST", "/messages/send")[0]
    assert call["headers"]["Authorization"] == "Bearer AT-1"
    raw = base64.urlsafe_b64decode(call["json"]["raw"])
    parsed = email.message_from_bytes(raw, policy=email.policy.default)
    assert parsed["Subject"] == subject
    assert "jane@example.com" in parsed["To"] and "agent@artchitectours.com" in parsed["From"]
    assert parsed.get_body(("plain",)).get_content().strip() == body
    assert "<br>" in parsed.get_body(("html",)).get_content()
    assert msg.direction == "out" and msg.thread_id == "th-1" and msg.opportunity_id == "opp-1" and msg.contact_id == "c1"
    assert msg.internet_message_id and msg.internet_message_id == parsed["Message-ID"]
    # reply keeps the thread and the RFC 2822 threading headers
    with Env(**GMAIL_ENV):
        with_fake(fake, lambda: crm_mail.send_email(db, user, contact, "Re: " + subject, "Merci", reply_to=msg))
    reply = fake.find("POST", "/messages/send")[1]
    assert reply["json"]["threadId"] == "th-1"
    rp = email.message_from_bytes(base64.urlsafe_b64decode(reply["json"]["raw"]), policy=email.policy.default)
    assert rp["In-Reply-To"] == msg.internet_message_id and msg.internet_message_id in rp["References"]
    assert db.query(models.CRMEmailMessage).count() == 2


def test_send_outlook_graph_payload():
    db, user, contact = make_db()
    connected_row(db, "outlook")
    fake = FakeHTTP([
        ("POST", "/me/messages/AAMk-1/send", (202, None)),
        ("POST", "graph.microsoft.com/v1.0/me/messages", (201, {"id": "AAMk-1", "conversationId": "conv-1", "internetMessageId": "<x@outlook>"})),
    ])
    with Env(**MS_ENV):
        msg = with_fake(fake, lambda: crm_mail.send_email(db, user, contact, "Your trip", "Hello\nJane"))
    create = fake.calls[0]
    assert create["url"].endswith("/v1.0/me/messages") and "ImmutableId" in create["headers"]["Prefer"]
    assert create["json"]["subject"] == "Your trip"
    assert create["json"]["body"]["contentType"] == "HTML" and "Hello<br>Jane" in create["json"]["body"]["content"]
    assert create["json"]["toRecipients"][0]["emailAddress"]["address"] == "jane@example.com"
    assert fake.calls[1]["url"].endswith("/me/messages/AAMk-1/send")
    assert msg.provider_message_id == "AAMk-1" and msg.thread_id == "conv-1" and msg.direction == "out"


def test_send_requires_connected_mailbox():
    db, user, contact = make_db()
    try:
        crm_mail.send_email(db, user, contact, "x", "y")
        raise AssertionError("expected MailNotConnected")
    except crm_mail.MailNotConnected as exc:
        assert exc.status == 409


# ───────────────────────────────────────────── sync

def _gmail_message(mid, sender, to, subject, labels):
    return {
        "id": mid, "threadId": "t-" + mid, "labelIds": labels, "snippet": "Hi &amp; welcome",
        "internalDate": str(int(time.time() * 1000)),
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [{"name": "From", "value": sender}, {"name": "To", "value": to},
                        {"name": "Subject", "value": subject}, {"name": "Message-ID", "value": f"<{mid}@mail>"},
                        {"name": "Date", "value": "Tue, 24 Nov 2026 10:00:00 +0100"}],
            "parts": [{"mimeType": "text/plain", "body": {"data": b64("Plain body " + mid)}},
                      {"mimeType": "text/html", "body": {"data": b64("<p>Html body</p>")}}],
        },
    }


def test_gmail_sync_is_idempotent():
    db, _user, contact = make_db()
    row = connected_row(db, "gmail")
    store = {
        "m1": _gmail_message("m1", "Jane Doe <jane@example.com>", "agent@artchitectours.com", "Question", ["INBOX", "UNREAD"]),
        "m2": _gmail_message("m2", "agent@artchitectours.com", "jane@example.com", "Answer", ["SENT"]),
    }
    fake = FakeHTTP([
        ("GET", "/gmail/v1/users/me/messages/m", lambda call: (200, store[call["url"].rsplit("/", 1)[1]])),
        ("GET", "/gmail/v1/users/me/messages", (200, {"messages": [{"id": "m1"}, {"id": "m2"}]})),
    ])
    with Env(**GMAIL_ENV):
        first = with_fake(fake, lambda: crm_mail.sync_contact(db, row, contact, opportunity_id="opp-9"))
        q = fake.find("GET", "/users/me/messages")[0]["params"]["q"]
        assert "from:jane@example.com" in q and "to:jane@example.com" in q
        gets_after_first = len(fake.find("GET", "/messages/m"))
        second = with_fake(fake, lambda: crm_mail.sync_contact(db, row, contact))
    assert first == 2 and second == 0
    assert len(fake.find("GET", "/messages/m")) == gets_after_first == 2  # known ids are not fetched again
    msgs = {m.provider_message_id: m for m in db.query(models.CRMEmailMessage).all()}
    assert set(msgs) == {"m1", "m2"}
    assert msgs["m1"].direction == "in" and msgs["m1"].is_read is False and msgs["m1"].body_text == "Plain body m1"
    assert msgs["m2"].direction == "out" and msgs["m1"].opportunity_id == "opp-9" and msgs["m1"].snippet == "Hi & welcome"
    assert row.last_synced_at is not None


def test_graph_sync_is_idempotent_and_mailbox_sync_matches_contacts():
    db, _user, contact = make_db()
    row = connected_row(db, "outlook")
    page = {"value": [
        {"id": "AA1", "conversationId": "cv", "internetMessageId": "<a1@x>", "subject": "Hello", "bodyPreview": "Hello there",
         "body": {"contentType": "text", "content": "Hello there"}, "from": {"emailAddress": {"address": "jane@example.com"}},
         "toRecipients": [{"emailAddress": {"address": "agent@artchitectours.com"}}], "ccRecipients": [],
         "sentDateTime": "2026-11-24T09:00:00Z", "isRead": False, "isDraft": False},
        {"id": "AA2", "conversationId": "cv", "subject": "Draft", "body": {"contentType": "text", "content": "x"},
         "from": {"emailAddress": {"address": "agent@artchitectours.com"}}, "toRecipients": [], "isDraft": True},
        {"id": "AA3", "conversationId": "cv2", "subject": "Newsletter", "body": {"contentType": "text", "content": "spam"},
         "from": {"emailAddress": {"address": "news@other.com"}}, "toRecipients": [{"emailAddress": {"address": "agent@artchitectours.com"}}],
         "sentDateTime": "2026-11-24T08:00:00Z", "isDraft": False},
    ]}
    fake = FakeHTTP([("GET", "graph.microsoft.com/v1.0/me/messages", (200, page))])
    with Env(**MS_ENV):
        r1 = with_fake(fake, lambda: crm_mail.sync_mailbox(db, row, days=7))
        r2 = with_fake(fake, lambda: crm_mail.sync_mailbox(db, row, days=7))
        n = with_fake(fake, lambda: crm_mail.sync_contact(db, row, contact))
    assert r1 == {"matched": 1, "new": 1} and r2 == {"matched": 1, "new": 0} and n == 0
    assert "receivedDateTime ge" in fake.calls[0]["params"]["$filter"]
    assert fake.calls[-1]["params"]["$search"] == '"participants:jane@example.com"'
    assert 'IdType="ImmutableId"' in fake.calls[0]["headers"]["Prefer"]
    msgs = db.query(models.CRMEmailMessage).all()
    assert [m.provider_message_id for m in msgs] == ["AA1"]
    assert msgs[0].contact_id == "c1" and msgs[0].direction == "in" and msgs[0].is_read is False


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception:  # noqa: BLE001
            failed += 1
            print(f"FAIL {name}\n{traceback.format_exc()}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)

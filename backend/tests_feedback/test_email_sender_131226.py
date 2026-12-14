"""Email sender (client decision 13/12/2026): no Brevo — every email is sent
by SMTP from info@artchitectours.com, the same for Trips and Tours; replies go
to info@artchitectours.com. Footer: "S.L." without a double period and
"Just reply to this email".

    python -m pytest backend/tests_feedback/test_email_sender_131226.py -q
"""
import importlib
import os
import sys

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402

from backend.brevo_services.app import services as brevo_services  # noqa: E402
from backend.brevo_services.app.config import settings as bsettings  # noqa: E402
from backend.brevo_services.app.integrations import identity  # noqa: E402
from backend.brevo_services.app.integrations import smtp as smtp_mod  # noqa: E402
from backend.we_travel_service.app import email_templates  # noqa: E402
from backend.we_travel_service.app.config import settings as wsettings  # noqa: E402
from backend.we_travel_service.app.services import EmailService  # noqa: E402

trip_email = importlib.import_module("backend.trip-service.app.email_service")
INFO = "info@artchitectours.com"


@pytest.fixture()
def prod_env(monkeypatch):
    """Production as it is today: the old SMTP account's From is still in .env."""
    for name in ("EMAIL_FROM", "EMAIL_FROM_NAME", "EMAIL_REPLY_TO"):
        monkeypatch.setattr(bsettings, name, None)
    monkeypatch.setattr(bsettings, "SMTP_FROM", "info@hirelexa.com")
    monkeypatch.setattr(bsettings, "SMTP_USER", "info@hirelexa.com")


def test_every_email_comes_from_info_artchitectours(prod_env):
    envelope, msg = smtp_mod.build_message("ana@example.com", "Hi", "<p>x</p>")
    assert envelope == INFO
    assert msg["From"] == f"Artchitectours <{INFO}>"
    assert msg["Reply-To"] is None  # replies already go to info@ (the From address)


def test_a_caller_sender_or_reply_to_is_kept(prod_env):
    _, msg = smtp_mod.build_message("ana@example.com", "Hi", "<p>x</p>",
                                    sender={"name": "Club"}, reply_to={"email": "club@artchitectours.com"})
    assert msg["From"] == f"Club <{INFO}>"
    assert msg["Reply-To"] == "club@artchitectours.com"


def test_env_can_change_the_address_and_reply_to(prod_env, monkeypatch):
    monkeypatch.setattr(bsettings, "EMAIL_FROM", "bookings@artchitectours.com")
    _, msg = smtp_mod.build_message("ana@example.com", "Hi", "<p>x</p>")
    assert msg["From"] == "Artchitectours <bookings@artchitectours.com>"
    assert msg["Reply-To"] == f"Artchitectours <{INFO}>"
    monkeypatch.setattr(bsettings, "EMAIL_REPLY_TO", "")
    assert smtp_mod.build_message("a@example.com", "Hi", "x")[1]["Reply-To"] is None


def test_campaign_default_sender_is_info(prod_env):
    assert brevo_services.default_sender() == {"name": "Artchitectours", "email": INFO}


def test_no_brevo_api_left():
    with pytest.raises(ImportError):
        importlib.import_module("backend.brevo_services.app.integrations.brevo")
    root = os.path.join(os.path.dirname(__file__), "..", "..")
    with open(os.path.join(root, "requirements.txt"), encoding="utf-8") as fh:
        assert "sib-api-v3-sdk" not in fh.read()


# ── every send path is SMTP ─────────────────────────────────────────────────
@pytest.fixture()
def smtp_calls(monkeypatch):
    log = []
    monkeypatch.setattr(smtp_mod.SMTPClient, "send", staticmethod(lambda *a, **k: log.append(k.get("to") or a[0]) or True))
    for s in (wsettings,):
        monkeypatch.setattr(s, "SMTP_HOST", "mail.artchitectours.com")
        monkeypatch.setattr(s, "SMTP_USER", INFO)
        monkeypatch.setattr(s, "SMTP_PASS", "secret")
    monkeypatch.setenv("SMTP_HOST", "mail.artchitectours.com")
    monkeypatch.setenv("SMTP_USER", INFO)
    monkeypatch.setenv("SMTP_PASS", "secret")
    return log


def test_we_travel_emails_go_by_smtp(smtp_calls):
    assert EmailService._send("ana@example.com", "S", "<p>x</p>") is True
    assert smtp_calls == ["ana@example.com"]


def test_trip_service_emails_go_by_smtp(smtp_calls):
    assert trip_email.send_email("ana@example.com", "S", "<p>x</p>") is True
    assert smtp_calls == ["ana@example.com"]


def test_marketing_platform_emails_go_by_smtp(smtp_calls):
    assert brevo_services.send_email("ana@example.com", "S", "<p>x</p>") is True
    assert smtp_calls == ["ana@example.com"]


def test_without_smtp_nothing_is_reported_as_sent(monkeypatch):
    monkeypatch.setattr(wsettings, "SMTP_HOST", None)
    assert EmailService._send("ana@example.com", "S", "<p>x</p>") is False


def test_footer_has_one_period_after_the_legal_name_and_invites_replies():
    _, html = email_templates.new_trip_email(
        trip_name="QA-TEST", destination="Peru", dates_label="11/12/2026 – 15/12/2026", duration_days=5,
        price="€ 133", hero_image=None, description=None, trip_url="https://example.com/trips/qa-test")
    assert "S.L.." not in html and "All rights reserved." in html
    assert "Just reply to this email" in html

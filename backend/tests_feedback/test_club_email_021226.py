"""Client feedback 02/12 §1.3: a Club membership application gets its own
confirmation email saying the Artchitectours Passport is included with the
membership; every other enquiry keeps the generic contact confirmation."""
import importlib
import os

# The service config modules build (lazy) Postgres engines at import time.
os.environ.setdefault("DB_USER", "test")
os.environ.setdefault("DB_PASSWORD", "test")

import pytest  # noqa: E402

email_service = importlib.import_module("backend.trip-service.app.email_service")
from backend.we_travel_service.app import email_registry as reg  # noqa: E402


@pytest.fixture()
def calls(monkeypatch):
    out = []

    def fake_registry(to, key, lang, variables, attachments=None):
        out.append(("registry", key, lang))
        return True

    monkeypatch.setattr(email_service, "_send_registry", fake_registry)
    return out


def test_club_application_uses_the_club_template(calls):
    assert email_service.send_inquiry_confirmation_email(
        "ana@example.com", "Ana", "", "fr", inquiry_type="Club Membership Application",
        destination="Club Membership",
    ) is True
    assert calls == [("registry", "club_application_confirmation", "fr")]


def test_other_enquiries_keep_the_contact_confirmation(calls):
    email_service.send_inquiry_confirmation_email(
        "ana@example.com", "Ana", "Hello", "en", inquiry_type="General Inquiry", destination="Japan",
    )
    assert calls == [("registry", "contact_confirmation", "en")]


@pytest.mark.parametrize("lang", ["en", "es", "fr"])
def test_club_template_mentions_the_passport_in_every_language(lang):
    subject, body = reg.T["club_application_confirmation"].defaults[lang]
    assert "{first_name}" in subject
    assert {"en": "Passport", "es": "Pasaporte", "fr": "Passeport"}[lang] in body


def test_fallback_copy_mentions_the_passport(monkeypatch):
    sent = []
    monkeypatch.setattr(email_service, "_send_registry", lambda *a, **k: None)
    monkeypatch.setattr(email_service, "_predefined_template", lambda name: None)
    monkeypatch.setattr(email_service, "send_email", lambda to, subject, body, attachments=None: sent.append((subject, body)) or True)
    email_service.send_inquiry_confirmation_email(
        "ana@example.com", "Ana", "", "en", inquiry_type="Club Membership Application",
    )
    subject, body = sent[0]
    assert "Club" in subject and "Passport" in body

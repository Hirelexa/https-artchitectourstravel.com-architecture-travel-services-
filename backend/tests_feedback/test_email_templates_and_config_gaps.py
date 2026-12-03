"""Audit 30/11 B2 (Make Your Own Trip + staff-recorded payment emails in Admin →
Email templates) and B8 (localhost URL settings warning). No database needed."""
import logging
import os
import sys
from types import SimpleNamespace

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402

from backend.we_travel_service.app import email_registry as reg, mot_service  # noqa: E402
from backend.we_travel_service.app import config as cfg  # noqa: E402
from backend.we_travel_service.app.email_templates import manual_payment_receipt_email  # noqa: E402
from backend.we_travel_service.app.services import EmailService  # noqa: E402

NEW_KEYS = {
    "manual_payment_receipt": True,      # True = keeps its built-in design until customised
    "mot_trip_voucher": True,
    "mot_flight_ticket": True,
    "mot_booking_approved": False,
    "mot_booking_declined": False,
    "mot_installment_charged": False,
    "mot_installment_charge_failed": False,
}


class BrokenDB:
    """No override table: every template behaves as "not customised"."""

    def query(self, *a, **k):
        raise RuntimeError("no db")

    def rollback(self):
        pass


@pytest.mark.parametrize("key", sorted(NEW_KEYS))
@pytest.mark.parametrize("lang", ["en", "es", "fr"])
def test_new_templates_are_listed_and_preview(key, lang):
    t = reg.T[key]
    assert set(t.defaults) == {"en", "es", "fr"}
    assert (t.builtin is not None) is NEW_KEYS[key]
    out = reg.preview(BrokenDB(), key, lang)
    assert out["html"] and out["subject"]
    assert out["source"] == ("built-in" if NEW_KEYS[key] else "default")
    # Editing the default (what the admin starts from) renders too.
    draft = reg.preview(BrokenDB(), key, lang, subject=t.default(lang)[0], body_html=t.default(lang)[1])
    assert "{" not in draft["subject"]


def test_list_includes_the_new_templates():
    keys = {row["key"] for row in reg.list_templates(BrokenDB())}
    assert set(NEW_KEYS) <= keys
    # 02/12 §1.3: Club applications get their own confirmation (Passport included).
    assert "club_application_confirmation" in keys
    assert len(keys) == 25


def _booking(**kw):
    base = dict(customer_email="laura@example.com", customer_name="Laura García", reference="MOT-7K2P9Q",
                source_language="es", currency="EUR", pending_balance=3200.0, id="b1")
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.fixture()
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(EmailService, "_send", staticmethod(lambda to, subject, body: out.append((to, subject, body)) or True))
    return out


def test_mot_notice_uses_the_default_template_in_the_booking_language(sent):
    mot_service._send_registry_email(
        BrokenDB(), "mot_booking_approved", _booking(),
        {"customer_name": "Laura García", "first_name": "Laura", "booking_ref": "MOT-7K2P9Q",
         "team_note": reg.team_note_html("Hotel upgraded", "es")},
        "fallback subject", "fallback body")
    (to, subject, body), = sent
    assert subject == "Tu viaje MOT-7K2P9Q está confirmado"
    assert "Hotel upgraded" in body and "Nota de nuestro equipo" in body


def test_mot_notice_uses_the_admin_version_or_is_switched_off(sent, monkeypatch):
    row = SimpleNamespace(enabled=True, subject="Booking {booking_ref} OK", body_html="<p>Dear {customer_name}</p>")
    monkeypatch.setattr(reg, "_override", lambda db, key, lang: row)
    mot_service._send_registry_email(BrokenDB(), "mot_installment_charged", _booking(),
                                     {"customer_name": "Laura", "booking_ref": "MOT-1"}, "s", "b")
    assert sent[-1][1] == "Booking MOT-1 OK" and "Dear Laura" in sent[-1][2]
    row.enabled = False
    mot_service._send_registry_email(BrokenDB(), "mot_installment_charged", _booking(), {}, "s", "b")
    assert len(sent) == 1


def test_builtin_design_is_sent_until_customised(sent):
    mot_service._send_registry_email(BrokenDB(), "mot_trip_voucher", _booking(), {}, "Tour Voucher — #MOT-1", "<html>design</html>")
    assert sent[-1][1:] == ("Tour Voucher — #MOT-1", "<html>design</html>")


def test_manual_receipt_builtin_keeps_todays_subject_and_content():
    subject, html = manual_payment_receipt_email(payment_id="p1", amount=1200.0, currency="EUR",
                                                 method="bank_transfer", status="completed", provider_ref="TRF-1")
    assert subject == "Payment Receipt: EUR 1200.0 received"
    for text in ("Payment Received!", "<strong>Amount Paid:</strong> EUR 1200.00", "BANK_TRANSFER", "COMPLETED", "TRF-1"):
        assert text in html


# ── B8 ───────────────────────────────────────────────────────────────────────
def test_localhost_urls_warn_outside_dev(monkeypatch, caplog):
    monkeypatch.setattr(cfg.settings, "TRIPS_SITE_URL", "http://localhost:8080")
    monkeypatch.setattr(cfg.settings, "APP_URL", "https://api.example.com")
    monkeypatch.delenv("APP_ENV", raising=False)
    logger = logging.getLogger("test.config")
    with caplog.at_level(logging.WARNING, logger="test.config"):
        assert cfg.warn_if_localhost_urls(logger) == ["TRIPS_SITE_URL"]
    assert "TRIPS_SITE_URL" in caplog.text
    monkeypatch.setenv("APP_ENV", "production")
    assert cfg.warn_if_localhost_urls(logger) == ["TRIPS_SITE_URL"]
    for env in ("development", "test"):
        monkeypatch.setenv("APP_ENV", env)
        assert cfg.warn_if_localhost_urls(logger) == []

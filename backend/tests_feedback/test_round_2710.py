"""Client feedback 27/10 — backend pieces that need no database:
day headings split from the body (2.4), settings validation and defaults
(B2–B4, 6.2), reminders switched off by default (B2), the company footer of
the automatic emails (B4) and the "newest first" order of reviews (6.2)."""
import os
import sys

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from backend.we_travel_service.app import site_settings  # noqa: E402
from backend.we_travel_service.app.utils.itinerary_text import split_day_heading, tidy_spacing  # noqa: E402


class BrokenDB:
    """Stands in for a session whose table is missing / database is down."""

    def query(self, *a, **k):
        raise RuntimeError("no db")

    def rollback(self):
        pass


def _fresh_cache():
    site_settings._cache.clear()


# ── 2.4 day titles that swallowed the body ───────────────────────────────────
def test_caps_heading_is_split_from_body():
    title = "HELSINKI ARRIVAL Arrival at Helsinki airport and transfer to the hotel."
    body = title + " Welcome dinner."
    new_title, new_body, changed = split_day_heading(title, body)
    assert changed
    assert new_title == "HELSINKI ARRIVAL"
    assert new_body.startswith("Arrival at Helsinki airport")


def test_short_real_title_is_left_alone():
    t, b, changed = split_day_heading("Day in Kyoto", "We visit the temples of Kyoto.")
    assert not changed and t == "Day in Kyoto" and b == "We visit the temples of Kyoto."


def test_tidy_spacing():
    assert tidy_spacing("Aalto´s house , then lunch") == "Aalto's house, then lunch"


# ── B2–B4 / 6.2 settings ────────────────────────────────────────────────────
def test_defaults_when_table_missing():
    _fresh_cache()
    assert site_settings.get_setting(BrokenDB(), "reminders") == {"paymentEnabled": False, "departureEnabled": False}
    _fresh_cache()
    assert site_settings.get_setting(BrokenDB(), "notifications")["teamEmails"] == ["info@artchitectours.com"]
    _fresh_cache()
    assert site_settings.get_setting(BrokenDB(), "reviews")["order"] == "newest"


def test_validate_team_emails_dedupes_and_drops_invalid():
    clean = site_settings._validate("notifications", {"teamEmails": ["info@artchitectours.com", "nope", " info@artchitectours.com ", "ops@x.com"]})
    assert clean == {"teamEmails": ["info@artchitectours.com", "ops@x.com"]}


def test_validate_reminders_and_reviews():
    assert site_settings._validate("reminders", {"paymentEnabled": 1}) == {"paymentEnabled": True, "departureEnabled": False}
    assert site_settings._validate("reviews", {"order": "weird"}) == {"order": "newest", "includeTourReviews": True}
    assert site_settings._validate("reviews", {"order": "manual"}) == {"order": "manual", "includeTourReviews": True}


def test_unknown_setting_rejected():
    import pytest

    with pytest.raises(ValueError):
        site_settings._validate("secrets", {})


def test_reminders_skipped_while_switched_off(monkeypatch):
    from backend.we_travel_service.app import services

    calls = []
    monkeypatch.setattr(site_settings, "get_setting", lambda db, key: {"paymentEnabled": False, "departureEnabled": False})
    monkeypatch.setattr(services.EmailService, "send_departure_reminders", staticmethod(lambda db, **k: calls.append("dep")))
    monkeypatch.setattr(services.EmailService, "send_payment_reminders", staticmethod(lambda db, **k: calls.append("pay")))
    res = services.EmailService.run_all_scheduled_reminders(None, target_days=7)
    assert calls == []
    assert "skipped" in res["pre_departure"] and "skipped" in res["payment_reminders"]

    monkeypatch.setattr(site_settings, "get_setting", lambda db, key: {"paymentEnabled": True, "departureEnabled": False})
    services.EmailService.run_all_scheduled_reminders(None, target_days=7)
    assert calls == ["pay"]


def test_email_footer_uses_company_setting(monkeypatch):
    from backend.we_travel_service.app import email_templates

    monkeypatch.setattr(site_settings, "company", lambda: {
        "name": "Artchitectours", "legalName": "Arquitectura Lúdica S.L.", "phone": "+34 600 000 000",
        "email": "hello@example.com", "address": "Some street 1, Barcelona", "website": "https://www.example.com",
        "license": "GC-000000", })
    html = email_templates._footer_band()
    assert "Arquitectura Lúdica S.L." in html and "hello@example.com" in html and "GC-000000" in html
    assert 'href="tel:+34600000000"' in html and ">example.com<" in html


def test_email_footer_falls_back_per_field(monkeypatch):
    from backend.we_travel_service.app import email_templates

    monkeypatch.setattr(site_settings, "company", lambda: {"name": "", "email": "x@y.z"})
    html = email_templates._footer_band()
    assert "x@y.z" in html and email_templates.COMPANY_NAME in html


# ── 6.2 newest first ────────────────────────────────────────────────────────
def test_reviews_newest_first_key():
    from backend.we_travel_service.app.routers.v1.site_reviews import _review_date_key

    rows = [
        {"id": "a", "year": 2023, "month": "March"},
        {"id": "b", "year": 2025, "month": "octubre"},
        {"id": "c", "year": 2025, "month": "Feb"},
        {"id": "d", "year": None, "month": None},
    ]
    ordered = sorted(rows, key=_review_date_key, reverse=True)
    assert [r["id"] for r in ordered] == ["b", "c", "a", "d"]

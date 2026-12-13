"""QA list 12/12/2026, batch 2 (Trips website CMS) — backend side.

* cms_seed_121226: the built-in Trips texts go into the CMS once, EN/ES/FR,
  only into empty fields; Contact → Club Passport move; newsletter consent.
* site settings: one licence number (company.licenceNumber), public endpoint,
  email footer.
* machine translation never touches emails / phones / codes / {placeholders}.
* Club membership applications go to the recipients set on the Club page.

SQLite in memory, from the repo root:
    python -m pytest backend/tests_feedback/test_cms_content_121226.py -q
"""
import json
import os
import sys

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from backend.we_travel_service.app import cms_seed_121226 as seed_mod  # noqa: E402
from backend.we_travel_service.app import crud, models  # noqa: E402
from backend.we_travel_service.app import site_settings as ss  # noqa: E402
from backend.we_travel_service.app.cms_json_translation import is_untranslatable, make_translator  # noqa: E402
from backend.we_travel_service.app.db_config import get_db  # noqa: E402
from backend.we_travel_service.app.routers.v1 import public_settings  # noqa: E402

TABLES = [
    models.CmsPage, models.CmsSection, models.CmsSectionItem, models.CmsSectionTranslation,
    models.CmsSectionItemTranslation, models.CmsForm, models.CmsFormField, models.SiteSetting,
    models.FormContactField, models.FormContactFieldTranslation,
    models.FormNewsletterField, models.FormNewsletterFieldTranslation, models.CmsFormTranslation,
]


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool) \
        .execution_options(schema_translate_map={"we_travel": None})
    models.Base.metadata.create_all(engine, tables=[m.__table__ for m in TABLES])
    session = sessionmaker(bind=engine)()
    ss._cache.clear()
    yield session
    session.close()
    ss._cache.clear()


def _fields(en, es, fr):
    return {"ENG": en, "ESP": es, "FRA": fr}


SEED = {
    "version": "cms-121226",
    "asset_prefix": "/src/assets/",
    "pages": {
        "about": {"title": "About Page", "sections": [
            {"key": "mission", "media_json": None, "items": [], "fields": _fields(
                {"title": "Your partner", "subtitle": "Company / Agency", "body": "P1\n\nP2", "image_url": None},
                {"title": "Su socio", "subtitle": "Empresa / Agencia", "body": "Es1\n\nEs2", "image_url": None},
                {"title": "Votre partenaire", "subtitle": "Entreprise / Agence", "body": "Fr1\n\nFr2", "image_url": None},
            )},
            {"key": "booking_badge", "media_json": None, "items": [], "fields": _fields(
                {"title": "Licence: {licence}", "subtitle": None, "body": None, "image_url": None},
                {"title": "Licencia: {licence}", "subtitle": None, "body": None, "image_url": None},
                {"title": "Licence : {licence}", "subtitle": None, "body": None, "image_url": None},
            )},
            {"key": "csr_principles", "media_json": None, "fields": _fields(*[{"title": None, "subtitle": None, "body": None, "image_url": None}] * 3),
             "items": [
                 _fields({"title": "Sustainable travel", "body": "We prioritize", "subtitle": None, "image_url": None, "link_url": None},
                         {"title": "Viajes sostenibles", "body": "Priorizamos", "subtitle": None, "image_url": None, "link_url": None},
                         {"title": "Voyages durables", "body": "Nous privilégions", "subtitle": None, "image_url": None, "link_url": None}),
                 _fields({"title": "Community", "body": "Our tours", "subtitle": None, "image_url": None, "link_url": None},
                         {"title": "Comunidad", "body": "Nuestros tours", "subtitle": None, "image_url": None, "link_url": None},
                         {"title": "Communauté", "body": "Nos circuits", "subtitle": None, "image_url": None, "link_url": None}),
             ]},
            {"key": "clients_list", "media_json": None, "fields": _fields(*[{"title": None, "subtitle": None, "body": None, "image_url": None}] * 3),
             "items": [_fields(
                 {"title": "AIA", "subtitle": "USA", "body": None, "image_url": None, "link_url": "Institutions & Colleges"},
                 {"title": "AIA", "subtitle": "EE. UU.", "body": None, "image_url": None, "link_url": "Institutions & Colleges"},
                 {"title": "AIA", "subtitle": "États-Unis", "body": None, "image_url": None, "link_url": "Institutions & Colleges"},
             )]},
        ]},
        "club": {"title": "Architecture Trips CLUB", "sections": [
            {"key": "passport_trips", "media_json": None, "fields": _fields(
                {"title": "Full trips & tours", "subtitle": None, "body": None, "image_url": None},
                {"title": "Viajes y tours completos", "subtitle": None, "body": None, "image_url": None},
                {"title": "Voyages et circuits complets", "subtitle": None, "body": None, "image_url": None},
            ), "items": [_fields(
                {"title": "From 2 trips", "body": "5% off", "subtitle": None, "image_url": None, "link_url": None},
                {"title": "A partir de 2 viajes", "body": "5 % de dto.", "subtitle": None, "image_url": None, "link_url": None},
                {"title": "À partir de 2 voyages", "body": "5 % de réduction", "subtitle": None, "image_url": None, "link_url": None},
            )]},
            {"key": "passport_banner", "media_json": None, "items": [], "fields": _fields(
                {"title": "", "subtitle": "", "body": "Included", "image_url": "/src/assets/contact-passport.jpg"},
                {"title": "", "subtitle": "", "body": "Incluido", "image_url": "/src/assets/contact-passport.jpg"},
                {"title": "", "subtitle": "", "body": "Inclus", "image_url": "/src/assets/contact-passport.jpg"},
            )},
        ]},
    },
}


def _page(db, slug, title="x"):
    page = models.CmsPage(slug=slug, title=title)
    db.add(page)
    db.flush()
    return page


def _section(db, page, key, rows=None, items=None, **parent):
    sec = models.CmsSection(page_id=page.id, section_key=key, **parent)
    db.add(sec)
    db.flush()
    for lang, values in (rows or {}).items():
        db.add(models.CmsSectionTranslation(section_id=sec.id, language=lang, **values))
    for i, item in enumerate(items or []):
        it = models.CmsSectionItem(section_id=sec.id, sort_order=i, **item.get("parent", {}))
        db.add(it)
        db.flush()
        for lang, values in item.get("rows", {}).items():
            db.add(models.CmsSectionItemTranslation(item_id=it.id, language=lang, **values))
    db.commit()
    return sec


def _served(db, slug, lang):
    page = db.query(models.CmsPage).filter_by(slug=slug).first()
    return {s["section_key"]: s for s in crud.get_translated_page_dict(db, page, lang)["sections"]}


def _no_mt(monkeypatch):
    """Fail the test if a read machine-translates (the seed must write ES/FR)."""
    from backend.we_travel_service.app import cms_json_translation as cjt

    def boom(text, lang):
        raise AssertionError(f"machine translation called for {text!r}")

    monkeypatch.setattr(cjt, "_default_translate", boom)


# ── seed: missing sections are created in three languages ────────────────────
def test_missing_sections_are_created_with_their_own_translations(db, monkeypatch):
    _no_mt(monkeypatch)
    stats = seed_mod.run_cms_seed_121226(db, seed=SEED)
    assert stats["sections_created"] >= 4 and not stats["skipped"]
    en, es, fr = (_served(db, "about", lang) for lang in ("ENG", "ESP", "FRA"))
    assert en["mission"]["title"] == "Your partner" and en["mission"]["body"] == "P1\n\nP2"
    assert es["mission"]["title"] == "Su socio" and fr["mission"]["subtitle"] == "Entreprise / Agence"
    assert [i["title"] for i in es["csr_principles"]["items"]] == ["Viajes sostenibles", "Comunidad"]
    # language-independent value (the client category) in every language
    assert {s["clients_list"]["items"][0]["link_url"] for s in (en, es, fr)} == {"Institutions & Colleges"}
    assert fr["clients_list"]["items"][0]["subtitle"] == "États-Unis"
    assert es["booking_badge"]["title"] == "Licencia: {licence}"


def test_saved_values_are_never_overwritten_and_empty_ones_are_filled(db, monkeypatch):
    _no_mt(monkeypatch)
    about = _page(db, "about")
    _section(db, about, "mission", title="Edited by the admin", subtitle=None, body="",
             rows={"ENG": {"title": "Edited by the admin", "subtitle": None, "body": ""},
                   "ESP": {"title": "Editado", "subtitle": None, "body": "P1\n\nP2"},  # English default left in Spanish
                   "FRA": {"title": "Modifié", "subtitle": "", "body": "Texte français"}})
    seed_mod.run_cms_seed_121226(db, seed=SEED)
    en, es, fr = (_served(db, "about", lang)["mission"] for lang in ("ENG", "ESP", "FRA"))
    assert en["title"] == "Edited by the admin"           # saved: kept
    assert en["subtitle"] == "Company / Agency"            # NULL: filled
    assert en["body"] == "P1\n\nP2"                        # blank: filled
    assert es["title"] == "Editado" and fr["title"] == "Modifié"
    assert es["body"] == "Es1\n\nEs2"                      # English built-in text in Spanish → translation
    assert es["subtitle"] == "Empresa / Agencia" and fr["subtitle"] == "Entreprise / Agence"
    assert fr["body"] == "Texte français"                  # saved French: kept


def test_rows_filled_by_position_only_when_the_counts_match(db, monkeypatch):
    _no_mt(monkeypatch)
    about = _page(db, "about")
    _section(db, about, "csr_principles", items=[
        {"parent": {"title": "Sustainable travel", "body": None},
         "rows": {"ENG": {"title": "Sustainable travel", "body": None}, "ESP": {"title": "Viajes sostenibles", "body": ""}}},
        {"parent": {"title": "Own principle", "body": "Own text"},
         "rows": {"ENG": {"title": "Own principle", "body": "Own text"}}},
    ])
    _section(db, about, "clients_list", items=[
        {"parent": {"title": "A"}}, {"parent": {"title": "B"}},  # 2 saved rows vs 1 built-in: kept as they are
    ])
    stats = seed_mod.run_cms_seed_121226(db, seed=SEED)
    en, es = _served(db, "about", "ENG"), _served(db, "about", "ESP")
    assert [i["body"] for i in en["csr_principles"]["items"]] == ["We prioritize", "Own text"]
    assert es["csr_principles"]["items"][0]["body"] == "Priorizamos"
    assert [i["title"] for i in en["clients_list"]["items"]] == ["A", "B"]
    assert any("rows kept" in line for line in stats["log"])


def test_seed_runs_once_and_force_is_still_safe(db, monkeypatch):
    _no_mt(monkeypatch)
    first = seed_mod.run_cms_seed_121226(db, seed=SEED)
    assert seed_mod.has_run(db)
    again = seed_mod.run_cms_seed_121226(db, seed=SEED)
    assert again["skipped"] is True
    sec = db.query(models.CmsSection).filter_by(section_key="mission").one()
    sec.title = "Changed later"
    db.commit()
    forced = seed_mod.run_cms_seed_121226(db, seed=SEED, force=True)
    assert forced["sections_created"] == 0 and first["sections_created"] > 0
    assert db.query(models.CmsSection).filter_by(section_key="mission").one().title == "Changed later"
    assert db.query(models.CmsSection).count() == first["sections_created"]


def test_dry_run_writes_nothing(db, monkeypatch):
    _no_mt(monkeypatch)
    stats = seed_mod.run_cms_seed_121226(db, seed=SEED, dry_run=True)
    assert stats["sections_created"] > 0
    assert db.query(models.CmsSection).count() == 0
    assert not seed_mod.has_run(db)


def test_pictures_uploaded_once_or_left_empty_without_public_storage(db, monkeypatch):
    from backend.we_travel_service.app import media_storage
    from backend.we_travel_service.app.config import settings

    monkeypatch.setattr(media_storage, "cloudinary_enabled", lambda: False)
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", None)
    stats = seed_mod.run_cms_seed_121226(db, seed=SEED)
    banner = _served(db, "club", "ENG")["passport_banner"]
    assert banner["image_url"] is None and banner["body"] == "Included"  # site keeps its bundled picture
    assert stats["assets_missing"] == ["contact-passport.jpg"]

    calls = []
    monkeypatch.setattr(media_storage, "store_bytes", lambda data, ext, **kw: calls.append(ext) or "https://cdn.example/p.jpg")
    monkeypatch.setattr(media_storage, "cloudinary_enabled", lambda: True)
    seed_mod.run_cms_seed_121226(db, seed=SEED, force=True)
    assert calls == [".jpg"]  # one upload for every language
    for lang in ("ENG", "ESP", "FRA"):
        assert _served(db, "club", lang)["passport_banner"]["image_url"] == "https://cdn.example/p.jpg"


# ── seed: Contact → Club passport move ───────────────────────────────────────
def test_contact_passport_moves_to_the_club_page(db, monkeypatch):
    _no_mt(monkeypatch)
    contact = _page(db, "contact")
    _section(db, contact, "passport", image_url="https://cdn.example/passport.jpg",
             rows={"ENG": {"image_url": "https://cdn.example/passport.jpg"}})
    _section(db, contact, "passport_trips", rows={"ENG": {"title": None}, "ESP": {"title": None}}, items=[
        {"parent": {"title": "From 2 trips", "body": "5% off"},
         "rows": {"ENG": {"title": "From 2 trips", "body": "5% off"}, "ESP": {"title": "De 2 viajes", "body": "5% de descuento"}}},
    ])
    _section(db, contact, "passport_visits", body="Every visa counts",
             rows={"ENG": {"body": "Every visa counts"}, "ESP": {"body": "Cada visado cuenta"}, "FRA": {"body": "Chaque visa compte"}},
             items=[{"parent": {"title": "From 5–6 visits", "body": "15% off"}}])
    stats = seed_mod.run_cms_seed_121226(db, seed=SEED)
    assert set(stats["passport_moved"]) >= {"passport_trips", "passport_visits", "passport_footer.title", "passport_banner.image_url"}
    en, es, fr = (_served(db, "club", lang) for lang in ("ENG", "ESP", "FRA"))
    assert en["passport_trips"]["title"] == "Full trips & tours"                      # empty title → built-in
    assert es["passport_trips"]["items"][0]["title"] == "De 2 viajes"                  # saved tier kept
    assert en["passport_visits"]["items"][0]["body"] == "15% off"                      # live value kept (flagged)
    assert en["passport_footer"]["title"] == "Every stamp counts"
    assert es["passport_footer"]["title"] == "Cada sello cuenta"
    assert fr["passport_footer"]["title"] == "Chaque tampon compte"
    assert en["passport_banner"]["image_url"] == "https://cdn.example/passport.jpg"   # saved picture, not the bundled one
    assert en["passport_banner"]["body"] == "Included"
    # the Contact sections are left in place (nothing deleted)
    assert db.query(models.CmsSection).filter_by(page_id=contact.id).count() == 3


# ── seed: newsletter consent ─────────────────────────────────────────────────
def test_newsletter_consent_becomes_an_optional_checkbox(db):
    # the tables the website reads (crud.get_decoupled_form)
    db.add(models.FormContactField(id="c1", name="subscribeNewsletter", label="Subscribe to newsletter",
                                   field_type="checkbox", required=True))
    db.add(models.FormContactField(id="c2", name="email", label="Email", field_type="email", required=True))
    db.add(models.FormNewsletterField(id="n1", name="subscribeNewsletter", label="Subscribe to newsletter",
                                      field_type="select", required=True,
                                      options_json=json.dumps(["true::Yes, subscribe me", "false::No"])))
    db.add(models.FormNewsletterFieldTranslation(field_id="n1", language="ESP", label="Suscribirse",
                                                 options_json=json.dumps(["true::Sí", "false::No"])))
    # the older cms_forms copy
    form = models.CmsForm(form_key="newsletter", title="newsletter")
    db.add(form)
    db.flush()
    db.add(models.CmsFormField(form_id=form.id, name="subscribeNewsletter", label="Subscribe", field_type="select",
                               required=True, options_json=json.dumps(["true::Yes", "false::No"])))
    db.commit()
    stats = seed_mod.run_cms_seed_121226(db, seed={"pages": {}})
    assert sorted(stats["forms_fixed"]) == ["contact", "newsletter", "newsletter (cms_forms)"]
    for model in (models.FormContactField, models.FormNewsletterField, models.CmsFormField):
        f = db.query(model).filter_by(name="subscribeNewsletter").one()
        assert (f.field_type, f.required, f.options_json) == ("checkbox", False, None)
    assert db.query(models.FormNewsletterFieldTranslation).one().options_json is None
    assert db.query(models.FormContactField).filter_by(name="email").one().required is True
    served = crud.get_decoupled_form(db, "newsletter", "ESP")
    consent = next(f for f in served["fields"] if f["name"] == "subscribeNewsletter")
    assert consent["field_type"] == "checkbox" and consent["required"] is False and not consent.get("options")
    assert seed_mod.run_cms_seed_121226(db, seed={"pages": {}}, force=True)["forms_fixed"] == []


def test_the_shipped_seed_file_is_complete():
    data = seed_mod.load_seed()
    assert set(data["pages"]) == {"club", "contact", "global-footer", "about", "services"}
    for page in data["pages"].values():
        for sec in page["sections"]:
            assert set(sec["fields"]) == {"ENG", "ESP", "FRA"}
            for item in sec["items"]:
                assert set(item) == {"ENG", "ESP", "FRA"}
    for name in data["assets"]:
        assert (seed_mod.ASSET_DIR / name).is_file(), name
    keys = {s["key"] for s in data["pages"]["about"]["sections"]}
    assert {"booking_intro", "booking_travel_penalties", "clients_list", "csr_eyebrow", "stats"} <= keys
    intro = next(s for s in data["pages"]["about"]["sections"] if s["key"] == "booking_intro")
    assert "{licence}" in intro["fields"]["ESP"]["body"] and "GC-002939" not in intro["fields"]["ENG"]["body"]


# ── licence number ───────────────────────────────────────────────────────────
def test_licence_number_setting_endpoint_and_email(db):
    app = FastAPI()
    app.include_router(public_settings.router, prefix="/public/settings")
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    assert client.get("/public/settings/company").json() == {"licenceNumber": None}
    assert ss.with_licence_number("Official License: GC-002758 · Insured", "") == "Official License: GC-002758 · Insured"

    ss.set_setting(db, "company", {**ss.DEFAULTS["company"], "licenceNumber": " GC-001234 "})
    assert client.get("/public/settings/company").json() == {"licenceNumber": "GC-001234"}
    assert ss.with_licence_number("Official License: GC-002758 · Insured", "GC-001234") == "Official License: GC-001234 · Insured"
    assert ss.with_licence_number("Licence {licence}", "GC-001234") == "Licence GC-001234"

    from backend.we_travel_service.app import email_templates

    ss._cache.clear()
    real = ss.get_setting
    ss.get_setting, saved = (lambda _db, key: real(db, key)), ss.get_setting
    try:
        assert "GC-001234" in email_templates._company()["license"]
    finally:
        ss.get_setting = saved


# ── machine translation ─────────────────────────────────────────────────────
@pytest.mark.parametrize("value", [
    "info@artchitectours.com", "a@x.com, b@y.org", "a@x.com\nb@y.org", "+34 935 196 690", "GC-002148",
    "15%", "28.5M", "8", "/club#join", "https://x.com",
])
def test_values_that_are_not_words_are_never_translated(value):
    assert is_untranslatable(value)
    mt = make_translator(lambda text, lang: "TRANSLATED")
    assert mt(value, "ESP") == value


def test_placeholders_survive_machine_translation():
    mt = make_translator(lambda text, lang: text.upper())
    assert mt("Thank you, {name}. We write to {email}.", "ESP") == "THANK YOU, {name}. WE WRITE TO {email}."
    lossy = make_translator(lambda text, lang: text.replace("[[0]]", "").upper())  # provider drops the marker
    assert lossy("Licence {licence} here", "ESP") == "LICENCE {licence} HERE"
    assert not is_untranslatable("From 2 trips") and not is_untranslatable("Mon – Fri: 09:00 – 19:00 CET")


# ── Club recipients ─────────────────────────────────────────────────────────
def test_club_recipients_from_the_club_page_else_team_emails(db, monkeypatch):
    monkeypatch.setattr(ss, "team_emails", lambda: ["info@artchitectours.com"])
    assert ss.club_recipients(db) == ["info@artchitectours.com"]
    club = _page(db, "club")
    _section(db, club, "membership_recipients", body="club@artchitectours.com",
             rows={"ENG": {"body": "club@artchitectours.com\nJordi <jordi@artchitectours.com>, CLUB@artchitectours.com"},
                   "ESP": {"body": "otro@ejemplo.com"}})
    assert ss.club_recipients(db) == ["club@artchitectours.com", "jordi@artchitectours.com"]


def test_club_applications_notify_the_club_recipients(monkeypatch):
    import importlib

    email_service = importlib.import_module("backend.trip-service.app.email_service")
    monkeypatch.setattr(ss, "club_recipients", lambda: ["club@artchitectours.com"])
    monkeypatch.setattr(ss, "team_emails", lambda: ["info@artchitectours.com"])
    monkeypatch.setenv("TEAM_NOTIFICATION_ENABLED", "1")
    sent = []
    monkeypatch.setattr(email_service, "_send_registry", lambda to, *a, **k: sent.append(to) or True)
    inquiry = {"first_name": "Ana", "email": "ana@example.com", "inquiry_type": "Club"}
    assert email_service.send_team_notification(inquiry, None, True)
    assert email_service.send_team_notification(inquiry)
    assert sent == ["club@artchitectours.com", "info@artchitectours.com"]

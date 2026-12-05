"""Client feedback 05/12/2026 — backend side of the shared contracts:

C1 published price (real / reduced / club) on the public trip payloads and the
   booking packages; C2 photo framing (galleryItems[].frame, heroImageFrame);
C3 JSON-aware translation of the Trips menu + startup repair of the live menu;
C4 redirects on CMS page / trip slug changes; C6 programme-based duration;
C7 publish = visible immediately (translations in the background).

Runs on a SQLite database (the we_travel schema mapped away), from the repo root:
    python -m pytest backend/tests_feedback/test_client_feedback_051226.py -q
Every machine-translation call is stubbed: nothing here touches the network.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402
import requests  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from backend.we_travel_service.app import (  # noqa: E402
    cms_json_translation as cjt,
    crud,
    db_config,
    models,
    services,
    translator as app_translator,
    url_redirects,
)
from backend.we_travel_service.app.db_config import get_db  # noqa: E402
from backend.we_travel_service.app.middleware import auth as auth_mw  # noqa: E402
from backend.we_travel_service.app.routers.v1 import content, public_tours, trips as trips_router  # noqa: E402
from backend.we_travel_service.app.utils import translator as utils_translator  # noqa: E402
from backend.we_travel_service.app.utils import trip_translation  # noqa: E402

UTC = timezone.utc


# ── Fixtures ─────────────────────────────────────────────────────────────────
MT_CALLS = []


def fake_mt(text, lang):
    """Deterministic stand-in for the machine translator: "[ESP] Next departures"."""
    MT_CALLS.append((text, lang))
    return f"[{str(lang).upper()}] {text}"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    MT_CALLS.clear()

    def blocked(*a, **k):
        raise AssertionError("network access in a test")

    monkeypatch.setattr(requests, "get", blocked)
    monkeypatch.setattr(requests, "post", blocked)
    monkeypatch.setattr(requests.Session, "request", blocked)
    monkeypatch.setattr(app_translator, "translate_text", fake_mt)
    monkeypatch.setattr(utils_translator, "translate_text_via_api", lambda text, code: f"[{code}] {text}")
    monkeypatch.setattr(
        utils_translator, "translate_batch_via_api", lambda texts, code: [f"[{code}] {t}" for t in texts]
    )
    monkeypatch.setattr(trips_router, "enqueue_and_broadcast", lambda *a, **k: None)
    monkeypatch.setattr(services, "enqueue_and_broadcast", lambda *a, **k: None, raising=False)


@pytest.fixture()
def session_factory(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    ).execution_options(schema_translate_map={"we_travel": None})
    for table in models.Base.metadata.sorted_tables:
        try:
            table.create(engine, checkfirst=True)
        except Exception:  # noqa: BLE001 - a few Postgres-only tables are not needed here
            pass
    factory = sessionmaker(bind=engine)
    # Background tasks (trip translations) open their own session.
    monkeypatch.setattr(db_config, "SessionLocal", factory)
    return factory


@pytest.fixture()
def db(session_factory):
    session = session_factory()
    yield session
    session.close()


class FakeUser:
    id = "u-admin"
    email = "admin@example.com"
    role = "admin"
    is_active = True
    first_name = "Ada"
    last_name = "Admin"


@pytest.fixture()
def client(db):
    app = FastAPI()
    app.include_router(public_tours.router, prefix="/public/tours")
    app.include_router(trips_router.router, prefix="/trips")
    app.include_router(content.router, prefix="/cms")
    app.dependency_overrides[get_db] = lambda: db
    for name in ("get_current_user", "require_admin", "require_staff", "get_optional_user"):
        app.dependency_overrides[getattr(auth_mw, name)] = lambda: FakeUser()
    return TestClient(app)


_n = [0]


def add_trip(db, slug, meta=None, *, status="UPCOMING", start_offset=60, itinerary_days=0,
             duration=None, duration_days=None, cover_image=None, title=None):
    _n[0] += 1
    start = datetime.now(UTC) + timedelta(days=start_offset) if start_offset is not None else None
    trip = models.Trip(
        id=f"trip-{slug}", slug=slug, title=title or slug.replace("-", " ").title(),
        destination=f"City {_n[0]}", status=status, trip_metadata=json.dumps(meta or {}),
        start_date=start, end_date=start + timedelta(days=6) if start else None,
        duration=duration, duration_days=duration_days, cover_image=cover_image,
        created_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=_n[0]),
    )
    db.add(trip)
    if start is not None:
        db.add(models.Tour(
            id=f"tour-{slug}", trip_id=trip.id, departure_date=start, return_date=start + timedelta(days=6),
            status="scheduled", available_slots=20, booked_slots=0,
        ))
    for day in range(1, itinerary_days + 1):
        db.add(models.Itinerary(id=f"it-{slug}-{day}", trip_id=trip.id, day_number=day, title=f"Day {day} visit"))
    db.commit()
    return trip


def list_item(client, slug, **params):
    res = client.get("/public/tours", params={"site": "trip", **params})
    assert res.status_code == 200, res.text
    items = {i["slug"]: i for i in res.json()["data"]}
    assert slug in items, list(items)
    return items[slug]


def detail(client, slug, **params):
    res = client.get(f"/public/tours/{slug}", params=params)
    assert res.status_code == 200, res.text
    return res.json()


# ── C1 published price ───────────────────────────────────────────────────────
PACKAGES = [
    {"id": "a", "name": "Single room", "fullPrice": 3000, "reducedPrice": 2400, "clubPrice": 2200, "currency": "EUR"},
    {"id": "b", "name": "Double room", "fullPrice": "2650", "reducedPrice": "2500", "clubPrice": 2300},
    # Not a reduction (above the full price) and an empty club price: ignored.
    {"id": "c", "name": "Suite", "fullPrice": 4000, "reducedPrice": 4100, "clubPrice": ""},
]


@pytest.mark.parametrize("mode,price,original,club", [
    (None, "€ 2,650", None, None),
    ("real", "€ 2,650", None, None),
    ("reduced", "€ 2,400", "€ 2,650", None),
    ("club", "€ 2,650", None, "€ 2,200"),
    ("all", "€ 2,400", "€ 2,650", "€ 2,200"),
    ("bogus", "€ 2,650", None, None),
])
def test_price_display_matrix_on_list_detail_and_upcoming(client, db, mode, price, original, club):
    meta = {"tripType": "trip", "packages": PACKAGES}
    if mode is not None:
        meta["priceDisplay"] = mode
    add_trip(db, "japan", meta)
    expected_mode = mode if mode in ("real", "reduced", "club", "all") else "real"
    for payload in (list_item(client, "japan"), detail(client, "japan"), list_item(client, "japan", upcoming="true")):
        assert payload["price"] == price
        assert payload["originalPrice"] == original
        assert payload["clubPrice"] == club
        assert payload["priceDisplay"] == expected_mode


def test_reduced_mode_without_a_valid_reduction_shows_the_real_price(client, db):
    add_trip(db, "oslo", {"priceDisplay": "all", "packages": [
        {"name": "Std", "fullPrice": 1900, "reducedPrice": 1900},  # not lower
        {"name": "Big", "fullPrice": 2100, "reducedPrice": "abc"},
    ]})
    item = list_item(client, "oslo")
    assert (item["price"], item["originalPrice"], item["clubPrice"]) == ("€ 1,900", None, None)


def test_reduction_never_struck_through_a_lower_real_price(client, db):
    # Package B's real price (1,500) is lower than package A's reduced price.
    add_trip(db, "rome", {"priceDisplay": "reduced", "packages": [
        {"name": "A", "fullPrice": 3000, "reducedPrice": 2000},
        {"name": "B", "fullPrice": 1500},
    ]})
    item = list_item(client, "rome")
    assert (item["price"], item["originalPrice"]) == ("€ 1,500", None)


def test_catalogue_trips_have_no_price_at_all(client, db):
    add_trip(db, "peru", {"tripOffered": "catalogue", "priceDisplay": "all", "packages": PACKAGES}, start_offset=None)
    for payload in (list_item(client, "peru"), detail(client, "peru")):
        assert payload["tripType"] == "catalogue"
        assert payload["price"] is None
        assert payload["originalPrice"] is None
        assert payload["clubPrice"] is None
    assert detail(client, "peru")["packages"] == []


def test_translated_payload_keeps_the_live_prices(client, db):
    trip = add_trip(db, "lisbon", {"priceDisplay": "reduced", "packages": PACKAGES})
    # A stored ES version from publish time carrying an outdated price.
    db.add(models.TripTranslation(
        trip_id=trip.id, language="ESP", status="ready",
        content_json=json.dumps({"title": "Lisboa", "price": "€ 9,999"}), source_hash="x",
    ))
    db.commit()
    for payload in (list_item(client, "lisbon", lang="es"), detail(client, "lisbon", lang="es")):
        assert payload["title"] == "Lisboa"
        assert (payload["price"], payload["originalPrice"]) == ("€ 2,400", "€ 2,650")


def test_booking_packages_charge_the_published_reduced_price(client, db):
    trip = add_trip(db, "tokyo", {"priceDisplay": "all", "packages": PACKAGES})
    packages = {p["id"]: p for p in detail(client, "tokyo")["packages"]}
    assert (packages["a"]["price"], packages["a"]["originalPrice"]) == (2400, 3000)
    assert (packages["b"]["price"], packages["b"]["originalPrice"]) == (2500, 2650)
    assert (packages["c"]["price"], packages["c"]["originalPrice"]) == (4000, None)

    # POST /public/bookings resolves the package with find_metadata_package.
    meta = crud._parse_trip_metadata(trip)
    chosen = crud.find_metadata_package(trip, meta, "a")
    assert chosen["price"] == 2400 and chosen["originalPrice"] == 3000
    # The lazily created TripPackage row records the REAL price, so a reduced
    # booking never lowers the trip's real price afterwards.
    row = crud.get_or_create_package_row(db, trip, chosen)
    assert row.price == 3000
    db.refresh(trip)
    assert crud.get_or_create_package_row(db, trip, chosen).id == row.id
    assert list_item(client, "tokyo")["originalPrice"] == "€ 3,000"  # rows win, as before


@pytest.mark.parametrize("mode", ["real", "club"])
def test_booking_packages_use_the_full_price_unless_reduced_is_published(client, db, mode):
    trip = add_trip(db, f"vienna-{mode}", {"priceDisplay": mode, "packages": PACKAGES})
    chosen = crud.find_metadata_package(trip, crud._parse_trip_metadata(trip), "a")
    assert chosen["price"] == 3000 and "originalPrice" not in chosen  # club is display-only


# ── C2 photo framing ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("raw,expected", [
    (None, None),
    ("x", None),
    ({}, None),
    ({"x": 50, "y": 50, "zoom": 1, "fit": "cover"}, None),
    ({"x": 30, "y": 70.123, "zoom": 1.5, "fit": "contain"}, {"x": 30.0, "y": 70.12, "zoom": 1.5, "fit": "contain"}),
    ({"x": 150, "y": -5, "zoom": 9, "fit": "stretch"}, {"x": 100.0, "y": 0.0, "zoom": 3.0, "fit": "cover"}),
    ({"x": "abc", "y": "20", "zoom": 0.2, "fit": "COVER"}, {"x": 50.0, "y": 20.0, "zoom": 1.0, "fit": "cover"}),
    ({"x": True, "y": float("nan"), "zoom": float("inf"), "fit": "contain"}, {"x": 50.0, "y": 50.0, "zoom": 1.0, "fit": "contain"}),
])
def test_frame_sanitising(raw, expected):
    assert crud.sanitize_image_frame(raw) == expected


def _gallery(*frames):
    return [{"url": f"https://img.example/{i}.jpg", "caption": f"Photo {i}", **({"frame": f} if f is not None else {})}
            for i, f in enumerate(frames)]


def test_gallery_frames_and_hero_frame_on_detail_and_list(client, db):
    gallery = _gallery(
        {"x": 20, "y": 80, "zoom": 2, "fit": "cover"},
        {"x": 50, "y": 50, "zoom": 1, "fit": "cover"},  # default -> dropped
        {"x": 500, "fit": "weird"},
    )
    add_trip(db, "porto", {"galleryItems": gallery}, cover_image=gallery[0]["url"])
    d = detail(client, "porto")
    assert d["galleryItems"][0]["frame"] == {"x": 20.0, "y": 80.0, "zoom": 2.0, "fit": "cover"}
    assert "frame" not in d["galleryItems"][1]
    assert d["galleryItems"][2]["frame"] == {"x": 100.0, "y": 50.0, "zoom": 1.0, "fit": "cover"}
    expected_hero = {"x": 20.0, "y": 80.0, "zoom": 2.0, "fit": "cover"}
    assert d["heroImageFrame"] == expected_hero
    assert list_item(client, "porto")["heroImageFrame"] == expected_hero
    assert list_item(client, "porto", upcoming="true")["heroImageFrame"] == expected_hero


def test_hero_frame_follows_the_hero_image_else_the_first_photo(client, db):
    gallery = _gallery({"x": 10, "y": 10, "zoom": 1, "fit": "contain"}, {"x": 90, "y": 90, "zoom": 1.2, "fit": "cover"})
    add_trip(db, "hero-second", {"galleryItems": gallery}, cover_image=gallery[1]["url"])
    add_trip(db, "hero-elsewhere", {"galleryItems": gallery}, cover_image="https://img.example/other.jpg")
    add_trip(db, "hero-default", {"galleryItems": _gallery(None, {"x": 1, "y": 1, "zoom": 1, "fit": "cover"})},
             cover_image="https://img.example/0.jpg")
    add_trip(db, "no-gallery", {})
    assert detail(client, "hero-second")["heroImageFrame"]["x"] == 90.0
    assert detail(client, "hero-elsewhere")["heroImageFrame"]["fit"] == "contain"
    assert detail(client, "hero-default")["heroImageFrame"] is None
    assert detail(client, "no-gallery")["heroImageFrame"] is None


# ── C3 menu translation ──────────────────────────────────────────────────────
MENU_EN = [
    {"label": "Next departures", "to": "/trips/next-departures"},
    {"label": "Make your own trip", "to": "/make-your-own-trip"},
    {"label": "Newsletter", "to": "/contact", "hash": "newsletter"},
    {"label": "Custom itineraries", "to": "/services", "search": "service=custom-itineraries"},
]


def _menu_section(db):
    page = crud.CmsPageCRUD.get_or_create(db, "global-header")
    return crud.CmsPageCRUD.get_or_create_section(db, page, "main_menu")


def _trans(db, item_id, lang):
    return db.query(models.CmsSectionItemTranslation).filter_by(item_id=item_id, language=lang).first()


def test_json_body_translates_only_labels(db):
    section = _menu_section(db)
    item = crud.CmsSectionItemCRUD.create(db, section.id, {
        "title": "Trips", "link_url": "/trips", "body": json.dumps(MENU_EN), "sort_order": 0,
    }, "ENG")
    for lang in ("ESP", "FRA"):
        tr = _trans(db, item.id, lang)
        assert tr.title == f"[{lang}] Trips"
        assert tr.link_url == "/trips"
        body = json.loads(tr.body)
        assert [e["label"] for e in body] == [f"[{lang}] {e['label']}" for e in MENU_EN]
        assert [(e.get("to"), e.get("hash"), e.get("search")) for e in body] == \
            [(e.get("to"), e.get("hash"), e.get("search")) for e in MENU_EN]
    sent = {text for text, _ in MT_CALLS}
    assert not any(text.startswith(("/", "#")) or "service=" in text for text in sent)
    assert "Trips" in sent and "Newsletter" in sent


def test_plain_text_body_is_translated_as_a_whole(db):
    section = _menu_section(db)
    item = crud.CmsSectionItemCRUD.create(db, section.id, {"title": "About", "body": "Who we are"}, "ENG")
    assert _trans(db, item.id, "ESP").body == "[ESP] Who we are"
    # A URL-only value is never machine translated.
    assert cjt.translate_cms_text("/trips/next-departures", "ESP") == "/trips/next-departures"
    assert cjt.translate_cms_body("https://example.com/x", "FRA") == "https://example.com/x"


def test_english_menu_edit_keeps_unchanged_translated_labels(db):
    section = _menu_section(db)
    item = crud.CmsSectionItemCRUD.create(db, section.id, {
        "title": "Trips", "link_url": "/trips", "body": json.dumps(MENU_EN),
    }, "ENG")
    # The client fixed the Spanish labels by hand.
    es_labels = ["Próximas salidas", "Haz tu propio viaje", "Boletín", "Itinerarios a medida"]
    es = _trans(db, item.id, "ESP")
    es.title = "Viajes"
    es.body = json.dumps([{**e, "label": lbl} for e, lbl in zip(MENU_EN, es_labels)], ensure_ascii=False)
    db.commit()
    MT_CALLS.clear()

    new_en = [
        {"label": "Next departures", "to": "/trips/next-departures"},                    # unchanged
        {"label": "Newsletter", "to": "/contact", "hash": "newsletter"},                  # moved, unchanged
        {"label": "Design your trip", "to": "/make-your-own-trip"},                      # label changed
        {"label": "Club", "to": "/club"},                                                 # new entry
    ]
    crud.CmsSectionItemCRUD.update(db, item, {"title": "Trips", "body": json.dumps(new_en)}, "ENG")

    es = _trans(db, item.id, "ESP")
    assert es.title == "Viajes"  # English title unchanged -> kept
    body = json.loads(es.body)
    assert [e["label"] for e in body] == ["Próximas salidas", "Boletín", "[ESP] Design your trip", "[ESP] Club"]
    assert [(e.get("to"), e.get("hash")) for e in body] == [(e.get("to"), e.get("hash")) for e in new_en]
    assert ("Next departures", "ESP") not in MT_CALLS
    # French had no hand edits: its labels stay the machine translations.
    fr = json.loads(_trans(db, item.id, "FRA").body)
    assert fr[0]["label"] == "[FRA] Next departures"

    crud.CmsSectionItemCRUD.update(db, item, {"title": "All trips"}, "ENG")
    assert _trans(db, item.id, "ESP").title == "[ESP] All trips"  # English changed -> re-translated


def test_rebuild_matches_entries_by_url_not_position():
    old_en = json.dumps([{"label": "A", "to": "/a"}, {"label": "B", "to": "/b", "hash": "x"}])
    old_es = json.dumps([{"label": "Ae", "to": "/a"}, {"label": "Be", "to": "/b", "hash": "x"}])
    new_en = json.dumps([{"label": "B", "to": "/b", "hash": "x"}, {"label": "A", "to": "/a"}, {"label": "A", "to": "/a"}])
    out = json.loads(cjt.rebuild_translated_body(new_en, old_en, old_es, "ESP", fake_mt))
    assert [e["label"] for e in out] == ["Be", "Ae", "[ESP] A"]


def test_non_english_create_sets_the_item_link(client, db):
    _menu_section(db)
    res = client.post(
        "/cms/pages/global-header/sections/main_menu/items", params={"lang": "ESP"},
        json={"title": "Club", "link_url": "/club", "image_url": "https://img.example/club.png"},
    )
    assert res.status_code == 201, res.text
    item = crud.CmsSectionItemCRUD.get_by_id(db, res.json()["id"])
    assert (item.link_url, item.image_url) == ("/club", "https://img.example/club.png")
    en = client.get("/cms/pages/global-header", params={"lang": "ENG"}).json()
    menu = next(s for s in en["sections"] if s["section_key"] == "main_menu")
    assert [i["link_url"] for i in menu["items"]] == ["/club"]


def _seed_broken_menu(db):
    section = _menu_section(db)
    item = models.CmsSectionItem(section_id=section.id, title="Trips", link_url="/trips",
                                 body=json.dumps(MENU_EN), sort_order=0)
    db.add(item)
    db.flush()
    broken_es = [
        {"label": "Próximas salidas", "to": "/viajes/próximas-salidas"},
        {"label": "Haz tu propio viaje", "to": "/haz tu propio viaje"},
        {"label": "Boletín", "to": "/contacto#newsletter"},
        {"label": "Itinerarios", "to": "/servicios", "search": "service=itinerarios-personalizados", "hash": "x"},
    ]
    db.add_all([
        models.CmsSectionItemTranslation(item_id=item.id, language="ENG", title="Trips", link_url="/trips",
                                         body=json.dumps(MENU_EN)),
        models.CmsSectionItemTranslation(item_id=item.id, language="ESP", title="Viajes", link_url="/viajes",
                                         body=json.dumps(broken_es, ensure_ascii=False)),
        # Different length: left alone (only the link is aligned).
        models.CmsSectionItemTranslation(item_id=item.id, language="FRA", title="Voyages", link_url="/voyages",
                                         body=json.dumps([{"label": "Prochains départs", "to": "/trips/prochains-départs"}])),
    ])
    db.commit()
    return item


def test_startup_menu_repair_fixes_translated_urls_and_is_idempotent(db, session_factory):
    item = _seed_broken_menu(db)
    stats = cjt.run_main_menu_repair(session_factory)
    assert stats["bodies_fixed"] == 1 and stats["links_fixed"] == 2 and stats["skipped"] == 1
    db.expire_all()
    es = _trans(db, item.id, "ESP")
    body = json.loads(es.body)
    assert [e["label"] for e in body] == ["Próximas salidas", "Haz tu propio viaje", "Boletín", "Itinerarios"]
    assert [(e.get("to"), e.get("hash"), e.get("search")) for e in body] == \
        [(e.get("to"), e.get("hash"), e.get("search")) for e in MENU_EN]
    assert es.link_url == "/trips"
    assert _trans(db, item.id, "FRA").link_url == "/trips"
    assert json.loads(_trans(db, item.id, "FRA").body)[0]["to"] == "/trips/prochains-départs"

    again = cjt.run_main_menu_repair(session_factory)
    assert again["bodies_fixed"] == 0 and again["links_fixed"] == 0
    assert not MT_CALLS  # the repair never machine translates


def test_startup_menu_repair_never_raises():
    def broken_factory():
        raise RuntimeError("database down")

    assert cjt.run_main_menu_repair(broken_factory) is None


def test_startup_menu_repair_is_wired_into_root_main():
    root_main = open(os.path.join(os.path.dirname(__file__), "..", "..", "main.py"), encoding="utf-8").read()
    assert "run_main_menu_repair" in root_main


# ── C4 redirects ─────────────────────────────────────────────────────────────
def redirects(client):
    res = client.get("/cms/pages/url-redirects", params={"lang": "ENG"})
    assert res.status_code == 200, res.text
    section = next((s for s in res.json()["sections"] if s["section_key"] == "redirects"), None)
    return sorted((i["title"], i["link_url"]) for i in (section["items"] if section else []))


def test_url_redirects_page_reads_empty_before_any_redirect(client):
    assert redirects(client) == []


def test_page_slug_changes_store_redirects_and_collapse_chains(client, db):
    assert client.post("/cms/pages", json={"slug": "old-page", "title": "Old"}).status_code == 201
    assert client.put("/cms/pages/old-page", json={"slug": "new-page"}).status_code == 200
    assert redirects(client) == [("/pages/old-page", "/pages/new-page")]

    assert client.put("/cms/pages/new-page", json={"slug": "newest-page"}).status_code == 200
    assert redirects(client) == [("/pages/new-page", "/pages/newest-page"), ("/pages/old-page", "/pages/newest-page")]

    # Back to the first slug: that URL is live again, nothing redirects to itself.
    assert client.put("/cms/pages/newest-page", json={"slug": "old-page"}).status_code == 200
    assert redirects(client) == [("/pages/new-page", "/pages/old-page"), ("/pages/newest-page", "/pages/old-page")]

    # A new page created at a redirected path removes that redirect.
    assert client.post("/cms/pages", json={"slug": "new-page"}).status_code == 201
    assert redirects(client) == [("/pages/newest-page", "/pages/old-page")]
    # Title-only edits never add redirects.
    assert client.put("/cms/pages/old-page", json={"title": "Renamed"}).status_code == 200
    assert redirects(client) == [("/pages/newest-page", "/pages/old-page")]


def test_trip_slug_change_stores_a_redirect(client, db):
    add_trip(db, "london-architecture", {"tripType": "trip"})
    res = client.put("/trips/trip-london-architecture", json={"slug": "London Contemporary Architecture"})
    assert res.status_code == 200, res.text
    assert res.json()["slug"] == "london-contemporary-architecture"
    assert redirects(client) == [("/trips/london-architecture", "/trips/london-contemporary-architecture")]
    assert url_redirects.list_redirects(db)[0]["to"] == "/trips/london-contemporary-architecture"

    # Saving again with the same slug changes nothing.
    assert client.put("/trips/trip-london-architecture", json={"slug": "london-contemporary-architecture"}).status_code == 200
    assert len(redirects(client)) == 1

    # A slug taken by another trip is uniquified; the redirect points to the real slug.
    add_trip(db, "berlin", {})
    res = client.put("/trips/trip-london-architecture", json={"slug": "berlin"})
    assert res.json()["slug"] == "berlin-2"
    assert redirects(client) == [
        ("/trips/london-architecture", "/trips/berlin-2"),
        ("/trips/london-contemporary-architecture", "/trips/berlin-2"),
    ]


def test_new_trip_at_a_redirected_path_drops_the_redirect(client, db):
    url_redirects.record_redirect(db, "/trips/milan", "/trips/milan-design-week")
    services.TripService.create_trip(db, services.schemas.TripCreate(
        title="Milan", slug="milan", destination="Milan", trip_metadata=json.dumps({"tripType": "trip"}),
    ))
    assert redirects(client) == []


def test_city_tour_slug_change_adds_no_trips_redirect(client, db):
    add_trip(db, "barcelona-gaudi", {"tripType": "tour"})
    assert client.put("/trips/trip-barcelona-gaudi", json={"slug": "gaudi-walk"}).status_code == 200
    assert redirects(client) == []


def test_make_your_own_trip_slug_change_stores_a_redirect(client, db):
    from backend.we_travel_service.app.routers import mot
    from backend.we_travel_service.app.schemas import mot_schemas

    cfg = models.MOTTripConfig(slug="japan-tokyo-kyoto", title="Japan: Tokyo & Kyoto")
    db.add(cfg)
    db.commit()
    mot.admin_update_trip(cfg.id, mot_schemas.MOTTripUpdate(slug="tokyo-and-kyoto"), db)
    assert redirects(client) == [("/make-your-own-trip/japan-tokyo-kyoto", "/make-your-own-trip/tokyo-and-kyoto")]


def test_redirect_failure_never_breaks_the_save(client, db, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("cms down")

    monkeypatch.setattr(url_redirects, "record_redirect", boom)
    add_trip(db, "chicago", {})
    res = client.put("/trips/trip-chicago", json={"slug": "chicago-architecture"})
    assert res.status_code == 200 and res.json()["slug"] == "chicago-architecture"
    assert client.post("/cms/pages", json={"slug": "p1"}).status_code == 201
    res = client.put("/cms/pages/p1", json={"slug": "p2"})
    assert res.status_code == 200 and res.json()["slug"] == "p2"
    assert redirects(client) == []


# ── C6 duration ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("meta,days,text,itinerary,exp_days,exp_text", [
    ({}, None, "4h", 6, 6, "6 days"),            # London: hours text, no days, 6-day programme
    ({}, 0, None, 6, 6, None),                   # null/0 -> programme length
    ({}, 1, "4h", 6, 6, "6 days"),               # tour defaults on a 6-day trip
    ({}, 1, "4h", 1, 1, "4h"),                   # a genuine one-day / hours item keeps its text
    ({}, 12, "12 days", 6, 12, "12 days"),        # stored values win
    ({}, 5, "8 h", 0, 5, "5 days"),
    ({"tripType": "tour"}, None, "4h", 3, None, "4h"),  # city tours keep their hours
])
def test_duration_days_fallback(client, db, meta, days, text, itinerary, exp_days, exp_text):
    site = "tour" if meta.get("tripType") == "tour" else "trip"
    add_trip(db, "dur", meta, duration=text, duration_days=days, itinerary_days=itinerary)
    res = client.get("/public/tours", params={"site": site})
    item = next(i for i in res.json()["data"] if i["slug"] == "dur")
    assert (item["duration_days"], item["duration"]) == (exp_days, exp_text)
    d = detail(client, "dur")
    assert d["duration_days"] == exp_days
    expected_detail_text = exp_text or (f"{exp_days} days" if exp_days else None)
    assert d["duration"] == expected_detail_text
    if itinerary and meta.get("tripType") != "tour":
        assert len(d["program"]) == itinerary
    meta_row = next((m["value"] for m in item["meta"] if m["label"] == "Duration"), None)
    assert meta_row == (exp_text or (f"{exp_days} Days" if exp_days else None))


# ── C7 publish ───────────────────────────────────────────────────────────────
def _draft(db, slug):
    return add_trip(db, slug, {"tripType": "trip", "packages": [{"name": "Std", "fullPrice": 2000}]}, status="DRAFT")


def test_publish_goes_live_immediately_even_when_translation_raises(client, db, monkeypatch):
    notified = []
    monkeypatch.setattr(services.EmailService, "notify_new_trip_background", staticmethod(notified.append))

    def mt_down(db_, english, lang):
        raise RuntimeError("translation provider timed out")

    monkeypatch.setattr(trip_translation, "build_overlay", mt_down)
    _draft(db, "copenhagen")
    assert client.get("/public/tours", params={"site": "trip"}).json()["data"] == []

    res = client.post("/trips/trip-copenhagen/publish")
    assert res.status_code == 200, res.text
    assert res.json()["status"].lower() == "upcoming"
    assert res.json()["translations_ready"] is False
    db.expire_all()
    trip = db.query(models.Trip).filter_by(id="trip-copenhagen").one()
    assert str(getattr(trip.status, "value", trip.status)).lower() == "upcoming"
    assert trip.translations_ready is False
    rows = {r.language: r.status for r in db.query(models.TripTranslation).filter_by(trip_id=trip.id)}
    assert rows == {"ESP": "failed", "FRA": "failed"}  # the background run happened, and failed
    assert notified == ["trip-copenhagen"]  # new-trip notification kept
    assert list_item(client, "copenhagen")["slug"] == "copenhagen"
    # The ES site falls back to on-the-fly translation.
    assert list_item(client, "copenhagen", lang="es")["title"].startswith("[es]")


def test_publish_marks_translations_ready_after_the_background_run(client, db, monkeypatch):
    monkeypatch.setattr(services.EmailService, "notify_new_trip_background", staticmethod(lambda trip_id: None))
    monkeypatch.setattr(trip_translation, "build_overlay",
                        lambda db_, english, lang: {"title": f"{english['title']} ({lang})"})
    _draft(db, "helsinki")
    res = client.post("/trips/trip-helsinki/publish")
    assert res.status_code == 200, res.text
    assert res.json()["translations_ready"] is False  # response sent before the background run
    db.expire_all()
    assert db.query(models.Trip).filter_by(id="trip-helsinki").one().translations_ready is True
    assert list_item(client, "helsinki", lang="fr")["title"] == "Helsinki (FRA)"


def test_publish_unknown_trip_is_404(client):
    assert client.post("/trips/nope/publish").status_code == 404


# ── C5 SEO sections: keys contain "/" ("path:/trips") ────────────────────────
@pytest.mark.parametrize("key", ["path:/", "path:/trips", "path:/trips/next-departures", "path:/pages/my-page"])
def test_seo_section_keys_with_slashes_can_be_saved(client, key):
    # The admin sends encodeURIComponent(key); uvicorn decodes %2F before routing.
    res = client.put(f"/cms/pages/seo/sections/{quote(key, safe='')}", params={"lang": "ENG"},
                     json={"title": "Meta title", "subtitle": "Meta description"})
    assert res.status_code == 200, res.text
    assert res.json()["section_key"] == key
    page = client.get("/cms/pages/seo", params={"lang": "ENG"}).json()
    saved = {s["section_key"]: s for s in page["sections"]}
    assert saved[key]["title"] == "Meta title"


def test_greedy_section_route_does_not_swallow_item_routes(client):
    created = client.post("/cms/pages/club/sections/privileges/items", params={"lang": "ENG"},
                          json={"title": "Card", "link_url": "https://example.com/p.jpg"})
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]
    updated = client.put(f"/cms/pages/club/sections/privileges/items/{item_id}", params={"lang": "ENG"},
                         json={"title": "Card 2"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["title"] == "Card 2"
    assert client.delete(f"/cms/pages/club/sections/privileges/items/{item_id}").status_code == 204

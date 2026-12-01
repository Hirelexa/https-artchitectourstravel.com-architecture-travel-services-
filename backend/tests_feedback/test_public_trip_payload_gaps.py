"""Audit 30/11 — public trip / tour payload (B4, B5, B6, B7). No database needed."""
import json
import os
import sys
from types import SimpleNamespace

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402

from backend.we_travel_service.app import crud, schemas  # noqa: E402
from backend.we_travel_service.app.routers.v1 import public_tours  # noqa: E402
from backend.we_travel_service.app.utils import catalogue_dates as cd  # noqa: E402


def _trip(meta=None, **kw):
    base = {"id": "t1", "destination_id": None, "trip_metadata": json.dumps(meta or {})}
    base.update(kw)
    return SimpleNamespace(**base)


# ── B4 destinationSlug ───────────────────────────────────────────────────────
class _FakeQuery:
    def __init__(self, result):
        self.result = result

    def filter(self, *a, **k):
        return self

    def first(self):
        return self.result


class _FakeDB:
    def __init__(self, dest):
        self.dest = dest

    def query(self, *a, **k):
        return _FakeQuery(self.dest)


@pytest.mark.parametrize("dest_type,expected", [("tours", "barcelona"), ("both", "barcelona"), (None, "barcelona"), ("trips", None)])
def test_destination_slug_only_for_tours_cities(dest_type, expected):
    dest = SimpleNamespace(id="d1", slug="barcelona", destination_type=dest_type)
    trip = _trip(destination_id="d1")
    assert crud._tours_destination_slug(_FakeDB(dest), trip) == expected
    # The record already loaded for the list item is reused (no second query).
    assert crud._tours_destination_slug(_FakeDB(None), trip, dest) == expected


def test_destination_slug_needs_the_destination_link():
    dest = SimpleNamespace(id="d1", slug="barcelona", destination_type="tours")
    # Name-matched destination record (no destination_id on the trip) → null.
    assert crud._tours_destination_slug(_FakeDB(dest), _trip(destination_id=None), dest) is None
    assert crud._tours_destination_slug(_FakeDB(None), _trip(destination_id="d1")) is None


def test_destination_slug_is_in_the_public_schemas():
    assert "destinationSlug" in schemas.PublicTourListItem.model_fields
    assert "destinationSlug" in schemas.PublicTourDetail.model_fields


# ── B5 translation source rule ───────────────────────────────────────────────
@pytest.mark.parametrize("source,shown", [
    ("wp:www.artchitectours.es", True), ("manual", True), (None, True), ("", True), ("mt", False), ("deepl", False),
])
def test_displayable_translation_rule(source, shown):
    entry = {"title": "Barcelona modernista", "description": "Texto"}
    if source is not None:
        entry["source"] = source
    trip = _trip({"tripType": "tour", "translations": {"es": entry}})
    out = crud.stored_language_text(trip, "es")
    assert (out is not None) is shown
    if shown:
        assert out["title"] == "Barcelona modernista"
        assert out["description"] == ["Texto"]


def _english_detail(trip_type="open"):
    return {
        "slug": "barcelona-gaudi", "title": "Barcelona: Modernism and Gaudí", "city": "Barcelona",
        "description": ["English original"], "descriptionHtml": "<p>English original</p>", "highlights": ["Sagrada Familia"],
        "tripType": trip_type, "dates": "17 Mar - 28 Mar 2027", "departures": [{"date": "2027-03-17"}],
        "customParagraphs": [], "postBookingTasks": [{"id": "x"}], "heroImage": "x.jpg",
    }


@pytest.fixture()
def no_machine_translation(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("tours must never be machine translated")

    import backend.we_travel_service.app.utils.trip_translation as tt
    import backend.we_travel_service.app.utils.translator as tr
    monkeypatch.setattr(tt, "get_ready_overlay", boom)
    monkeypatch.setattr(tr, "translate_trip_detail", boom)
    monkeypatch.setattr(public_tours.PublicTourCRUD, "related_slugs", staticmethod(lambda db, trip: []))


def test_tour_detail_uses_original_text_and_never_mt(monkeypatch, no_machine_translation):
    trip = _trip({"tripType": "tour", "translations": {"es": {
        "title": "Barcelona: Modernismo y Gaudí", "city": "Barcelona",
        "description": "Primer párrafo\n\nSegundo párrafo", "source": "wp:www.artchitectours.es"}}})
    monkeypatch.setattr(public_tours, "trip_to_public_detail", lambda t, r, db: _english_detail())
    out = public_tours.public_detail_for(None, trip, "es")
    assert out["title"] == "Barcelona: Modernismo y Gaudí"
    assert out["description"] == ["Primer párrafo", "Segundo párrafo"]
    assert out["descriptionHtml"] is None  # the English "About" HTML is not shown next to it


def test_tour_with_only_a_machine_translation_keeps_english(monkeypatch, no_machine_translation):
    trip = _trip({"tripType": "tour", "translations": {"es": {"title": "Traducción automática", "source": "mt"}}})
    monkeypatch.setattr(public_tours, "trip_to_public_detail", lambda t, r, db: _english_detail())
    out = public_tours.public_detail_for(None, trip, "es")
    assert out["title"] == "Barcelona: Modernism and Gaudí"
    assert out["description"] == ["English original"]


def test_catalogue_dates_are_stripped_after_the_overlay(monkeypatch, no_machine_translation):
    trip = _trip({"tripType": "tour", "translations": {"fr": {"title": "Barcelone", "source": "manual"}}})
    monkeypatch.setattr(public_tours, "trip_to_public_detail", lambda t, r, db: _english_detail("catalogue"))
    out = public_tours.public_detail_for(None, trip, "fr")
    assert out["title"] == "Barcelone"
    assert out["dates"] is None and out["departures"] == []


def test_trips_keep_their_stored_translation(monkeypatch):
    import backend.we_travel_service.app.utils.trip_translation as tt
    monkeypatch.setattr(tt, "get_ready_overlay", lambda db, trip_id, lang, list_only=False: {"title": "Viaje a Japón"})
    monkeypatch.setattr(public_tours.PublicTourCRUD, "related_slugs", staticmethod(lambda db, trip: []))
    monkeypatch.setattr(public_tours, "trip_to_public_detail", lambda t, r, db: {**_english_detail(), "descriptionHtml": None})
    out = public_tours.public_detail_for(None, _trip({"tripType": "trip"}), "es")
    assert out["title"] == "Viaje a Japón"


# ── B6 internal fields not public ────────────────────────────────────────────
def test_public_detail_schema_drops_internal_fields():
    payload = {**_english_detail(), "departures": [], "checkoutQuestions": [{"q": 1}], "postBookingTasks": [{"id": "x"}]}
    dumped = schemas.PublicTourDetail(**payload).model_dump()
    assert "checkoutQuestions" not in dumped and "postBookingTasks" not in dumped
    assert "tasks" in dumped  # participant tasks stay


# ── B7 catalogue free-text dates ─────────────────────────────────────────────
@pytest.mark.parametrize("before,after", [
    # live examples (30/11) — English, Spanish, French
    ("NEXT EDITION MARCH 17-28 2027 Welcome to Japan!", "Welcome to Japan!"),
    ("September 1-9, 2025 Discover the Architectural Wonders", "Discover the Architectural Wonders"),
    ("Del 1 al 9 de septiembre de 2025 ¡Descubra", "¡Descubra"),
    ("DAY 1 - September 1st, 2025 - Arrival in Seattle", "DAY 1 - Arrival in Seattle"),
    ("DAY 1 Saturday 28 December- Seville", "DAY 1 - Seville"),
    ("DAY 1: Sunday, January 14, 2024 - Country of origin - Doha", "DAY 1: Country of origin - Doha"),
    ("DÍA 1- MARTES- 23/07/24 -INTRODUCCIÓN A OSLO", "DÍA 1- INTRODUCCIÓN A OSLO"),
    ("JOUR 1 - 1er septembre 2025 - Arrivée à Seattle", "JOUR 1 - Arrivée à Seattle"),
    ("by Artchitectours. From Sunday 14 to Saturday 20 January 2024 Envied, praised", "by Artchitectours. Envied, praised"),
    ("4-day travel program from September 11 to 14 Artchitectours presents", "4-day travel program Artchitectours presents"),
    ("5-Day Trip Program — from June 28th to July 2nd, 2026 DOWNLOAD", "5-Day Trip Program DOWNLOAD"),
    ("(4 days between April 20 and November 24, 2024):", "(4 days):"),
    ("Programa de 7 días del 11 al 17 de septiembre de 2023 Idioma", "Programa de 7 días Idioma"),
    ("SEVILLE + CADIZ Trip scheduled for late 2023. Dates to be confirmed soon. Download", "SEVILLE + CADIZ Download"),
    ("Exclusive \"Inhotim\" Edition 21th - 30th of January 2027 10-day Architectural Trip",
     "Exclusive \"Inhotim\" Edition 10-day Architectural Trip"),
    ("Optional extension - Gaudi's masterpieces (4th of July)", "Optional extension - Gaudi's masterpieces"),
    # never touched: years and event dates in prose
    ("the 2025 Architecture Biennale, built in 2008 (Snøhetta)", "the 2025 Architecture Biennale, built in 2008 (Snøhetta)"),
    ("The Biennale will be held from Saturday, April 20 to Sunday, November 24, 2024 (preview on April 17, 18 and 19)",
     "The Biennale will be held from Saturday, April 20 to Sunday, November 24, 2024 (preview on April 17, 18 and 19)"),
    ("Venice & Biennale Arte 2024", "Venice & Biennale Arte 2024"),
    ("Every Saturday at 10:00 from the Plaça Reial", "Every Saturday at 10:00 from the Plaça Reial"),
])
def test_strip_text_dates(before, after):
    assert cd.strip_text_dates(before) == after


def test_program_titles_and_conditions():
    assert cd.strip_heading_date("September 1st, 2025 - Arrival in Seattle") == "Arrival in Seattle"
    assert cd.strip_heading_date("TUESDAY- 23/07/24 -INTRODUCTION TO OSLO") == "INTRODUCTION TO OSLO"
    assert cd.strip_heading_date("Saturday 28 December. Participants arrive") == "Participants arrive"
    assert cd.strip_heading_date("INTRODUCTION TO VENICE AND SAN MARCO") == "INTRODUCTION TO VENICE AND SAN MARCO"
    assert cd.strip_condition_lines([
        "Registration: payment of", "Deadline to register for the trip:", "18 November 2024",
        "2nd and final payment: July 1st 2024", "Cancellation 90 days before: 15%",
    ]) == ["Registration: payment of", "Cancellation 90 days before: 15%"]


def test_html_attributes_are_left_alone():
    html = '<p>September 1-9, 2025 <a href="/SV_1-9-September-2025.pdf">Programme</a></p>'
    assert cd.strip_html_dates(html) == '<p><a href="/SV_1-9-September-2025.pdf">Programme</a></p>'


def test_only_catalogue_trips_lose_text_dates():
    open_trip = {"tripType": "open", "description": ["NEXT EDITION MARCH 17-28 2027 Welcome"]}
    assert crud.strip_catalogue_dates(dict(open_trip))["description"] == ["NEXT EDITION MARCH 17-28 2027 Welcome"]
    cat = {"tripType": "catalogue", "description": ["NEXT EDITION MARCH 17-28 2027 Welcome"],
           "program": [{"title": "Monday 11 September 2023- Arrival to Venice", "body": "x"}]}
    out = crud.strip_catalogue_dates(cat)
    assert out["description"] == ["Welcome"]
    assert out["program"][0]["title"] == "Arrival to Venice"

"""Audit 30/11 B3: reading a Tours city page (CMS slug destination-<slug>) in a
language without text of its own must not save a copy of the English text into
that language. The English text is returned as a fallback, flagged
is_fallback / fallback_lang so the Admin can show the fields as empty."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from backend.tours_service.app import crud, models, schemas, translator  # noqa: E402

_TABLES = [
    models.CmsPage.__table__,
    models.CmsSection.__table__,
    models.CmsSectionItem.__table__,
    models.CmsSectionTranslation.__table__,
    models.CmsSectionItemTranslation.__table__,
]


@pytest.fixture()
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'tours.db'}").execution_options(schema_translate_map={"tours": None})
    models.Base.metadata.create_all(engine, tables=_TABLES)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _section(db, page, key, eng, sort=0):
    sec = models.CmsSection(page_id=page.id, section_key=key, sort_order=sort, **eng)
    db.add(sec)
    db.flush()
    db.add(models.CmsSectionTranslation(section_id=sec.id, language="ENG", **eng))
    return sec


def _rows(db):
    return db.query(models.CmsSectionTranslation).count() + db.query(models.CmsSectionItemTranslation).count()


def _city_page(db, slug="destination-barcelona"):
    page = models.CmsPage(slug=slug, title="Barcelona")
    db.add(page)
    db.flush()
    intro = _section(db, page, "intro", {"title": "Barcelona", "body": "English intro"}, 0)
    tips = _section(db, page, "tips", {"title": "Tips", "body": "English tips"}, 1)
    db.add(models.CmsSectionTranslation(section_id=tips.id, language="ESP", title="Consejos", body="Texto original de artchitectours.es"))
    pros = _section(db, page, "pros", {"title": "Pros", "body": "English pros"}, 2)
    # Stale copy saved on read by the old code: same text as English.
    db.add(models.CmsSectionTranslation(section_id=pros.id, language="ESP", title="Pros", body="English pros"))
    item = models.CmsSectionItem(section_id=intro.id, title="Gaudi", body="English item", link_url="/tour/x", sort_order=0)
    db.add(item)
    db.flush()
    db.add(models.CmsSectionItemTranslation(item_id=item.id, language="ENG", title="Gaudi", body="English item", link_url="/tour/x"))
    db.commit()
    db.refresh(page)
    return page


def test_city_page_language_without_text_falls_back_to_english_without_writing(db):
    page = _city_page(db)
    before = _rows(db)

    out = crud.get_translated_page_dict(db, page, "ESP")

    assert _rows(db) == before  # nothing persisted on read
    by_key = {s["section_key"]: s for s in out["sections"]}
    assert by_key["intro"]["is_fallback"] is True
    assert by_key["intro"]["fallback_lang"] == "ENG"
    assert (by_key["intro"]["title"], by_key["intro"]["body"]) == ("Barcelona", "English intro")
    assert by_key["tips"]["is_fallback"] is False
    assert by_key["tips"]["fallback_lang"] is None
    assert by_key["tips"]["body"] == "Texto original de artchitectours.es"
    # A row that only holds a copy of the English text counts as "no text".
    assert by_key["pros"]["is_fallback"] is True
    item = by_key["intro"]["items"][0]
    assert item["is_fallback"] is True and item["fallback_lang"] == "ENG"
    assert (item["title"], item["body"], item["link_url"]) == ("Gaudi", "English item", "/tour/x")

    # The flags survive the endpoint's response model.
    validated = schemas.CmsPageOut.model_validate(out).model_dump()
    assert validated["sections"][0]["is_fallback"] is True
    assert validated["sections"][0]["items"][0]["fallback_lang"] == "ENG"


def test_city_page_english_read_writes_nothing(db):
    page = models.CmsPage(slug="destination-lisbon")
    db.add(page)
    db.flush()
    db.add(models.CmsSection(page_id=page.id, section_key="hero", title="Lisbon", body="Legacy column text"))
    db.commit()
    db.refresh(page)

    out = crud.get_translated_page_dict(db, page, "ENG")

    assert _rows(db) == 0
    assert out["sections"][0]["title"] == "Lisbon"
    assert out["sections"][0]["is_fallback"] is False


def test_other_pages_keep_machine_translation_on_read(db, monkeypatch):
    monkeypatch.setattr(translator, "translate_text", lambda text, lang: f"[{lang}] {text}")
    page = models.CmsPage(slug="home")
    db.add(page)
    db.flush()
    _section(db, page, "hero", {"title": "Welcome", "body": "Hello"})
    db.commit()
    db.refresh(page)

    out = crud.get_translated_page_dict(db, page, "ESP")

    sec = out["sections"][0]
    assert (sec["title"], sec["body"], sec["is_fallback"]) == ("[ESP] Welcome", "[ESP] Hello", False)
    saved = db.query(models.CmsSectionTranslation).filter_by(language="ESP").one()
    assert saved.title == "[ESP] Welcome"

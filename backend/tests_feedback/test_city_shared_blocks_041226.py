"""Tours website comments 2/12 (city pages, Admin §1.1): the shared blocks of
every city page — features, what makes our tours different, pros and cons,
tips — are seeded on `city-pages-shared` at startup without ever overwriting
Admin Portal edits, and read back in every language (English fallback).

From the repo root:
    python -m pytest backend/tests_feedback/test_city_shared_blocks_041226.py -q
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from backend.tours_service.app import crud, models  # noqa: E402
from backend.tours_service.app.city_shared_blocks import PAGE_SLUG, seed_city_shared_blocks  # noqa: E402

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


def _page(db, lang="ENG"):
    return crud.get_translated_page_dict(db, crud.get_cms_page(db, PAGE_SLUG), lang)


def _sec(out, key):
    return next(s for s in out["sections"] if s["section_key"] == key)


def test_seeds_every_block_with_the_client_texts(db):
    filled = seed_city_shared_blocks(db)
    assert filled == ["features", "unique", "pros", "cons", "tips"]
    out = _page(db)
    features = _sec(out, "features")
    assert features["title"] == "Features of our tours"
    assert [i["title"] for i in features["items"]] == [
        "Guides", "Format", "Duration", "Languages", "Group size", "Transport", "Accessibility",
    ]
    assert "25 participants per guide" in features["items"][4]["body"]
    unique = _sec(out, "unique")
    assert unique["title"] == "What makes our tours different?"
    assert unique["body"].count("<p>") == 3
    assert len(_sec(out, "pros")["items"]) == 5 and _sec(out, "pros")["subtitle"] == "Pros"
    assert len(_sec(out, "cons")["items"]) == 5 and _sec(out, "cons")["subtitle"] == "Cons"
    tips = _sec(out, "tips")
    assert [i["title"] for i in tips["items"]][0] == "Define your interests and objectives."


def test_is_idempotent_and_never_overwrites_admin_edits(db):
    seed_city_shared_blocks(db)
    page = crud.get_cms_page(db, PAGE_SLUG)
    crud.upsert_cms_section(db, page, "unique", {"title": "Edited by the client"}, lang="ENG", translate=False)
    assert seed_city_shared_blocks(db) == []
    out = _page(db)
    assert _sec(out, "unique")["title"] == "Edited by the client"
    assert len(_sec(out, "features")["items"]) == 7  # no duplicated rows


def test_fills_an_existing_but_empty_section_and_keeps_other_blocks(db):
    page = crud.get_or_create_cms_page(db, PAGE_SLUG)
    crud.upsert_cms_section(db, page, "guides", {"title": "Our guides", "body": "Guides text"}, lang="ENG", translate=False)
    crud.upsert_cms_section(db, page, "tips", {"title": ""}, lang="ENG", translate=False)
    assert "tips" in seed_city_shared_blocks(db)
    out = _page(db)
    assert len(_sec(out, "tips")["items"]) == 4
    assert _sec(out, "guides")["body"] == "Guides text"


def test_other_languages_read_the_english_text_without_storing_copies(db):
    seed_city_shared_blocks(db)
    before = db.query(models.CmsSectionTranslation).count() + db.query(models.CmsSectionItemTranslation).count()
    out = _page(db, "ESP")
    assert _sec(out, "features")["items"][0]["title"] == "Guides"
    after = db.query(models.CmsSectionTranslation).count() + db.query(models.CmsSectionItemTranslation).count()
    assert after == before  # city pages are never machine translated or copied on read

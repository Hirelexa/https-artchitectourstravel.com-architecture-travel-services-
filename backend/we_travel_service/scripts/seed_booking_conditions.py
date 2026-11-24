"""Client comments 27/10 #6.4 — make every booking condition (and the About ›
Clients texts) editable in the Admin, in every language.

The About page's booking conditions were never in the CMS: the Trips website
showed texts written into its code, in English on every language version, so
the Admin fields edited nothing. This script copies those texts — word for
word, see data/booking_conditions_en.json (extracted from the website) — into
the CMS sections the Admin already edits:

  clients_intro             About › Clients heading and introduction
  clients_featured          title of the featured-partners showcase
  clients_cta               closing banner (eyebrow + quote)
  booking_intro             heading, eyebrow, preamble, licence number
  booking_travel_rules      tab label + rules 1–11
  booking_travel_penalties  table title, intro sentence, footnote + 6 rows
  booking_tours_rules       tab label + rules 1–4
  booking_tours_penalties   table title, intro sentence, notice + 5 rows
  booking_legal             tab label + 3 cards

English is saved first; the server then fills Spanish and French with its
automatic translation (like any English save in the Admin) — those must be
reviewed in Admin → Content → About page.

Only EMPTY sections are filled: anything already typed in the Admin is kept.
Dry run by default:

    python backend/we_travel_service/scripts/seed_booking_conditions.py
    python backend/we_travel_service/scripts/seed_booking_conditions.py --apply
"""
import json
import os
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, REPO_ROOT)
DATA = os.path.join(os.path.dirname(__file__), "data", "booking_conditions_en.json")
SECTION_FIELDS = ("title", "subtitle", "body", "image_url")


def main(apply: bool) -> int:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(REPO_ROOT, ".env"))
    from backend.we_travel_service.app import models
    from backend.we_travel_service.app.crud import CmsPageCRUD, CmsSectionItemCRUD
    from backend.we_travel_service.app.db_config import SessionLocal

    data = json.load(open(DATA, encoding="utf-8"))
    db = SessionLocal()
    plan = []
    try:
        page = CmsPageCRUD.get_or_create(db, "about")
        for order, (key, spec) in enumerate(data.items(), start=100):
            fields = spec.get("section", {k: spec.get(k) for k in SECTION_FIELDS if spec.get(k)})
            items = spec.get("items", [])
            section = (
                db.query(models.CmsSection)
                .filter(models.CmsSection.page_id == page.id, models.CmsSection.section_key == key)
                .first()
            )
            eng = None
            if section is not None:
                eng = (
                    db.query(models.CmsSectionTranslation)
                    .filter(
                        models.CmsSectionTranslation.section_id == section.id,
                        models.CmsSectionTranslation.language == "ENG",
                    )
                    .first()
                )
            has_text = bool(eng and any((getattr(eng, f) or "").strip() for f in ("title", "subtitle", "body")))
            has_items = bool(section is not None and section.items)
            if has_text and (has_items or not items):
                plan.append((key, "kept", "already filled in the Admin"))
                continue
            if not has_text:
                plan.append((key, "section", json.dumps(fields, ensure_ascii=False)[:140]))
                if apply:
                    section = CmsPageCRUD.upsert_section(db, page, key, {**fields, "sort_order": order}, "ENG")
            if items and not has_items:
                for idx, item in enumerate(items):
                    plan.append((key, f"row {idx + 1}", f"{item['title']} — {item['body'][:90]}"))
                    if apply:
                        if section is None:
                            section = CmsPageCRUD.get_or_create_section(db, page, key)
                        CmsSectionItemCRUD.create(db, section.id, {**item, "sort_order": idx}, "ENG")
        for row in plan:
            print(" | ".join(row))
        if not apply:
            print(f"\nDry run: {len(plan)} line(s). Re-run with --apply to write them.")
            return 0
        db.commit()
        print(f"\nDone: {len(plan)} line(s). Review the Spanish and French texts in Admin → Content → About page.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv))

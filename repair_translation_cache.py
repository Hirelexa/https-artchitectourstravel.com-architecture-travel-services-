"""One-off: purge poisoned rows from we_travel.translation_cache.

Earlier, when the Google endpoint returned HTTP 429, translate_text() stored the
untranslated ENGLISH text as the "translation" and cached it forever, so ES/FR
pages kept serving English for those strings. This deletes those rows (multi-word
substantive strings whose translation equals the source) so they get
re-translated on next use by the now multi-provider translator.

    python repair_translation_cache.py            # dry run - counts only
    python repair_translation_cache.py --apply    # delete them
"""
import argparse

from backend.we_travel_service.app.db_config import SessionLocal
from sqlalchemy import text

# (a) translated == source AND multi-word AND long enough that a real en->es/fr
#     translation would essentially never be byte-identical  (failed-Google poison)
# (b) translated_text is actually an MT provider ERROR MESSAGE, not a translation
#     (MyMemory "QUERY LENGTH LIMIT EXCEEDED...", "MYMEMORY WARNING...", etc.)
_WHERE = """
  FROM we_travel.translation_cache
  WHERE (
        (translated_text = source_text
         AND target_lang IN ('es', 'fr')
         AND length(source_text) >= 12
         AND source_text LIKE '% %')
     OR  upper(translated_text) LIKE 'QUERY LENGTH LIMIT%'
     OR  upper(translated_text) LIKE 'MYMEMORY WARNING%'
     OR  upper(translated_text) LIKE '%MAX ALLOWED QUERY%'
     OR  upper(translated_text) LIKE 'PLEASE SELECT TWO DISTINCT LANGUAGES%'
     OR  upper(translated_text) LIKE '%IS AN INVALID SOURCE LANGUAGE%'
  )
"""
_SELECT = "SELECT count(*) " + _WHERE
_DELETE = "DELETE " + _WHERE


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="actually delete (default: dry run)")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        total = db.execute(text("SELECT count(*) FROM we_travel.translation_cache")).scalar()
        poisoned = db.execute(text(_SELECT)).scalar()
        print(f"translation_cache rows            : {total}")
        print(f"poisoned (English cached as ES/FR): {poisoned}")
        if not args.apply:
            print("\nDry run. Re-run with --apply to delete the poisoned rows.")
            return
        db.execute(text(_DELETE))
        db.commit()
        remaining = db.execute(text("SELECT count(*) FROM we_travel.translation_cache")).scalar()
        print(f"\nDeleted {poisoned} rows. translation_cache now has {remaining} rows.")
    finally:
        db.close()


if __name__ == "__main__":
    main()

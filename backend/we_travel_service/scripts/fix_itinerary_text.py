"""Fix itinerary day titles and typos in the stored trip data (client feedback 27/10 #2.4).

1. Day titles that swallowed the start of the day's text (WordPress import:
   the title was the first ~80 characters of the body) get their real heading;
   the heading is removed from the start of the body. Same logic the public
   API applies live (app/utils/itinerary_text.py).
2. Spacing: "District , an" → "District, an"; "Aalto´s" → "Aalto's".
3. The typo corrections below (each listed in the client report).
4. " (COPY)" removed from trip titles.

Dry run by default. From the repo root:

    python backend/we_travel_service/scripts/fix_itinerary_text.py               # show every change
    python backend/we_travel_service/scripts/fix_itinerary_text.py --apply       # write (JSON backup first)
    python backend/we_travel_service/scripts/fix_itinerary_text.py --apply --retranslate   # + refresh ES/FR

A CSV of every change is written next to this script on each run.
"""
import csv
import json
import os
import re
import sys
from datetime import datetime, timezone

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, REPO_ROOT)

# (wrong, right) — exact text, applied to day titles/texts, trip descriptions,
# "About this trip", highlights, hotels and custom paragraphs.
CORRECTIONS = [
    ("visiti Aalto", "visit Aalto"),
    ("we will vist ", "we will visit "),
    ("Minnaert Buidling", "Minnaert Building"),
    ("Viist of the Cité radieuse", "Visit of the Cité radieuse"),
    ("for an welcome dinner", "for a welcome dinner"),
    ("an guided architectonical tour", "a guided architectural tour"),
    ("accomodation", "accommodation"),
    ("i deally located", "ideally located"),
    ("thehotel", "the hotel"),
    ("yu will", "you will"),
    ("a fter check out", "after check-out"),
    ("Public Libray", "Public Library"),
    ("ofWashington", "of Washington"),
    ("Museum of PopCulture", "Museum of Pop Culture"),
    ("Alberni Tower(Kengo Kuma)", "Alberni Tower (Kengo Kuma)"),
    ("Herzog & deMeuron", "Herzog & de Meuron"),
    ("appreaciate the the chinese architecture", "appreciate Chinese architecture"),
    ("a a contemporary building", "a contemporary building"),
    ("Bjørvika Bjørvika is", "Bjørvika. Bjørvika is"),
    ("Ollantaytampo", "Ollantaytambo"),
    ("Machu Pichu", "Machu Picchu"),
    ("THRUSDAY", "THURSDAY"),
    ("D ubai Creek", "Dubai Creek"),
    ("APRIL 22th", "APRIL 22nd"),
    ("APRIL 23th", "APRIL 23rd"),
    ("APRIL 26st", "APRIL 26th"),
]
COPY_SUFFIX = re.compile(r"\s*[\(\[]\s*copy\s*[\)\]]\s*$|\s+-\s*copy$", re.I)


def correct(text):
    if not text or not isinstance(text, str):
        return text
    from backend.we_travel_service.app.utils.itinerary_text import tidy_spacing

    out = text
    for wrong, right in CORRECTIONS:
        out = out.replace(wrong, right)
    return tidy_spacing(out)


def correct_obj(value):
    if isinstance(value, str):
        return correct(value)
    if isinstance(value, list):
        return [correct_obj(v) for v in value]
    if isinstance(value, dict):
        return {k: (correct_obj(v) if k in ("title", "content", "contentHtml", "location", "name", "description") else v)
                for k, v in value.items()}
    return value


def main(apply: bool, retranslate: bool) -> int:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(REPO_ROOT, ".env"))
    from backend.we_travel_service.app import models
    from backend.we_travel_service.app.db_config import SessionLocal
    from backend.we_travel_service.app.utils.itinerary_text import split_day_heading

    db = SessionLocal()
    changes = []
    backup = []
    changed_trips = set()
    try:
        trips = db.query(models.Trip).all()
        for trip in trips:
            slug = trip.slug or trip.id
            if trip.title and COPY_SUFFIX.search(trip.title):
                new = COPY_SUFFIX.sub("", trip.title).strip()
                changes.append((slug, "trip.title", trip.title, new))
                backup.append({"table": "trips", "id": trip.id, "field": "title", "old": trip.title})
                if apply:
                    trip.title = new
                changed_trips.add(trip.id)
            new_desc = correct(trip.description)
            if new_desc != trip.description:
                changes.append((slug, "trip.description", trip.description, new_desc))
                backup.append({"table": "trips", "id": trip.id, "field": "description", "old": trip.description})
                if apply:
                    trip.description = new_desc
                changed_trips.add(trip.id)
            try:
                meta = json.loads(trip.trip_metadata) if trip.trip_metadata else {}
            except (TypeError, ValueError):
                meta = {}
            meta_changed = False
            for key in ("about", "aboutHtml", "description", "highlights", "hotels", "customParagraphs", "includedItems", "notIncludedItems"):
                if key in meta:
                    new_val = correct_obj(meta[key])
                    if new_val != meta[key]:
                        changes.append((slug, f"trip_metadata.{key}", json.dumps(meta[key], ensure_ascii=False)[:300], json.dumps(new_val, ensure_ascii=False)[:300]))
                        meta[key] = new_val
                        meta_changed = True
            if meta_changed:
                backup.append({"table": "trips", "id": trip.id, "field": "trip_metadata", "old": trip.trip_metadata})
                if apply:
                    trip.trip_metadata = json.dumps(meta, ensure_ascii=False)
                changed_trips.add(trip.id)
            for it in sorted(trip.itineraries, key=lambda i: i.day_number or 0):
                title, body, split = split_day_heading(it.title, it.description or "")
                title, body = correct(title), correct(body)
                if title != (it.title or "") or body != (it.description or ""):
                    if title != (it.title or ""):
                        changes.append((slug, f"day {it.day_number} title", it.title, title))
                    if body != (it.description or ""):
                        changes.append((slug, f"day {it.day_number} text", (it.description or "")[:200], body[:200]))
                    backup.append({"table": "itineraries", "id": it.id, "title": it.title, "description": it.description})
                    if apply:
                        it.title, it.description = title, body
                    changed_trips.add(trip.id)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        here = os.path.dirname(__file__)
        report = os.path.join(here, f"fix_itinerary_text.changes.{stamp}.csv")
        with open(report, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["trip", "field", "before", "after"])
            w.writerows(changes)
        print(f"{len(changes)} change(s) in {len(changed_trips)} trip(s). Details: {report}")
        if not apply:
            print("Dry run — nothing written. Re-run with --apply.")
            return 0
        bpath = os.path.join(here, f"fix_itinerary_text.backup.{stamp}.json")
        with open(bpath, "w", encoding="utf-8") as fh:
            json.dump(backup, fh, ensure_ascii=False, indent=1)
        db.commit()
        print(f"Written. Backup: {bpath}")
        if retranslate:
            from backend.we_travel_service.app.utils.trip_translation import regenerate_trip_translations_by_id

            for trip_id in changed_trips:
                try:
                    regenerate_trip_translations_by_id(trip_id)
                    print("  ES/FR refreshed:", trip_id)
                except Exception as exc:  # noqa: BLE001
                    print("  ES/FR refresh failed:", trip_id, exc)
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv, "--retranslate" in sys.argv))

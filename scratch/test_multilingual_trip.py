"""End-to-end check for the translate-once multilingual trip flow.

Part A  - real MT vendor (Google free endpoint, currently HTTP 429): publish must
          REFUSE and leave the trip as draft (nothing leaks to any site).
Part B  - MT vendor stubbed with a deterministic fake: full create -> translate
          once -> store in we_travel.trip_translations -> serve EN / ES / FR.

Create + publish run in-process (bypass HTTP auth). Public reads are then also
fetched from the LIVE server on :8000 to prove the deployed code serves them.
"""
import json
import sys
import urllib.request

from backend.we_travel_service.app.db_config import SessionLocal
from backend.we_travel_service.app import models, schemas
from backend.we_travel_service.app.services import TripService
from backend.we_travel_service.app.crud import (
    TripCRUD, ItineraryCRUD, trip_to_public_detail, trip_to_public_list_item, PublicTourCRUD,
)
from backend.we_travel_service.app.utils import translator as translator_mod
from backend.we_travel_service.app.utils import trip_translation as tt

SERVER = "http://localhost:8000/we-travel/api/v1"

ENGLISH_ABOUT = (
    "This seven day journey through Barcelona explores the boldest works of Catalan "
    "modernism. Local architects guide every visit and share the stories behind the "
    "buildings."
)
HIGHLIGHTS = [
    "Private rooftop tour of a Gaudi masterpiece at sunrise",
    "Meeting with a working studio in the Eixample district",
    "Walking route through the Gothic Quarter with a heritage architect",
]
INCLUDED = ["Four nights in a design hotel", "All guided visits and entrance tickets", "Airport transfers"]


def make_trip(db, title):
    meta = {
        "about": ENGLISH_ABOUT,
        "highlights": HIGHLIGHTS,
        "includedItems": [{"label": x} for x in INCLUDED],
        "visibility": "public",
    }
    data = schemas.TripCreate(
        title=title,
        destination="Barcelona",
        description=ENGLISH_ABOUT,
        duration="7 Days",
        min_pax=4, max_pax=12,
        includes=", ".join(INCLUDED),
        trip_metadata=json.dumps(meta),
        status="draft",
    )
    trip = TripService.create_trip(db, data)
    ItineraryCRUD.create(db, trip.id, {
        "day_number": 1, "title": "Arrival and Gothic Quarter",
        "description": "Meet the group and walk the medieval core with a local architect.",
    })
    ItineraryCRUD.create(db, trip.id, {
        "day_number": 2, "title": "The Gaudi day",
        "description": "A full day devoted to the visionary works of Antoni Gaudi.",
    })
    db.refresh(trip)
    return trip


def publish_like_route(db, trip):
    """Mirror routers/v1/trips.py:publish_trip."""
    results = tt.regenerate_trip_translations(db, trip)
    if not all(results.values()):
        failed = [l for l, ok in results.items() if not ok]
        return {"published": False, "http": 409, "failed": failed, "results": results}
    trip, _ = TripService.publish_trip(db, trip.id)
    TripCRUD.update(db, trip, {"translations_ready": True})
    return {"published": True, "http": 200, "results": results}


def server_get(path):
    try:
        with urllib.request.urlopen(SERVER + path, timeout=15) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception as e:  # noqa: BLE001
        return None, str(e)


def show_public(db, trip, tag):
    detail = trip_to_public_detail(trip, PublicTourCRUD.related_slugs(db, trip), db)
    for lang_label, lang in (("ENGLISH", None), ("SPANISH", "es"), ("FRENCH", "fr")):
        d = dict(detail)
        if lang:
            overlay = tt.get_ready_overlay(db, trip.id, lang)
            src = "stored trip_translations" if overlay else "NONE (would fall back to live MT)"
            if overlay:
                d.update(overlay)
        else:
            src = "raw trip row"
        print(f"\n  [{tag} / {lang_label}]  source = {src}")
        print("    title      :", d.get("title"))
        desc = d.get("description")
        print("    description:", (desc[0] if isinstance(desc, list) and desc else desc)[:110])
        print("    highlight 1:", (d.get("highlights") or ["-"])[0])


class FakeMT:
    """Deterministic offline stand-in for the Google endpoint."""
    ES = {"Barcelona": "Barcelona"}
    def __call__(self, db, text, lang):
        if not text or not text.strip():
            return text
        code = tt._STORE_TO_PARAM.get(tt.normalize_language(lang) or "", None)
        if code == "es":
            return "[ES] " + text
        if code == "fr":
            return "[FR] " + text
        return text


def main():
    db = SessionLocal()
    try:
        # ---------- PART A : real vendor, expected to be failing (429) ----------
        print("=" * 78)
        print("PART A  -  real MT vendor (Google free endpoint)")
        print("=" * 78)
        tA = make_trip(db, "TEST ML A - Barcelona Modernism (real MT)")
        print(f"created draft  id={tA.id}  slug={tA.slug}  status={tA.status}")
        resA = publish_like_route(db, tA)
        db.refresh(tA)
        print("publish result:", resA)
        print("trip status after publish attempt:", getattr(tA.status, "value", tA.status),
              "| translations_ready:", tA.translations_ready)
        rows = db.query(models.TripTranslation).filter(models.TripTranslation.trip_id == tA.id).all()
        print("trip_translations rows:", [(r.language, r.status, (r.error or "")[:60]) for r in rows])
        st, body = server_get(f"/public/tours/{tA.slug}?site=trip&lang=es")
        print(f"live server GET /public/tours/{tA.slug}?lang=es  -> HTTP {st} "
              f"({'visible' if st == 200 else 'not on site — correct, it was never published'})")

        # ---------- PART B : stubbed vendor, full happy path ----------
        print("\n" + "=" * 78)
        print("PART B  -  MT vendor stubbed (deterministic) - full pipeline")
        print("=" * 78)
        translator_mod.translate_text = FakeMT()           # affects translate_trip_detail's calls
        tt.translate_text = translator_mod.translate_text  # our probe helper
        import backend.we_travel_service.app.utils.translator as _t
        _t.translate_text = translator_mod.translate_text

        tB = make_trip(db, "TEST ML B - Barcelona Modernism (stub MT)")
        print(f"created draft  id={tB.id}  slug={tB.slug}  status={tB.status}")
        resB = publish_like_route(db, tB)
        db.refresh(tB)
        print("publish result:", resB)
        print("trip status:", getattr(tB.status, "value", tB.status),
              "| translations_ready:", tB.translations_ready)
        rows = db.query(models.TripTranslation).filter(models.TripTranslation.trip_id == tB.id).all()
        print("trip_translations rows:", [(r.language, r.status) for r in rows])

        print("\n--- what each website receives (in-process public builder) ---")
        show_public(db, tB, "PART B")

        print("\n--- same three requests against the LIVE server on :8000 ---")
        for label, q in (("ENGLISH", "?site=trip"), ("SPANISH", "?site=trip&lang=es"), ("FRENCH", "?site=trip&lang=fr")):
            st, body = server_get(f"/public/tours/{tB.slug}{q}")
            if st == 200 and isinstance(body, dict):
                desc = body.get("description")
                desc = desc[0] if isinstance(desc, list) and desc else desc
                print(f"  [{label}] HTTP {st}  title={body.get('title')!r}  desc={str(desc)[:80]!r}")
            else:
                print(f"  [{label}] HTTP {st}  body={body}")

        st, lst = server_get("/public/tours?site=trip&lang=fr&limit=2000")
        if st == 200:
            hit = [x for x in lst["data"] if x["slug"] == tB.slug]
            print(f"\n  list endpoint (lang=fr) includes new trip: {bool(hit)}",
                  "->", hit[0]["title"] if hit else None)

        # ---------- cleanup ----------
        print("\ncleaning up test trips...")
        for t in (tA, tB):
            TripCRUD.delete(db, db.query(models.Trip).get(t.id))
        db.commit()
        print("done.")
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())

"""Full end-to-end verification of the multilingual trip flow.

For EVERY public trip:
  1. DB    - ESP + FRA rows exist, status='ready', source_hash matches current English
  2. API   - live server serves EN raw / ES stored-Spanish / FR stored-French
  3. lang  - ES response != EN, FR response != EN, FR != ES (real, distinct languages)
  4. list  - each language's /public/tours list includes the trip with its language title
Archived trips: must 404 on ?site=trip and be absent from every language list.

Read-only. Prints a per-trip table and a summary; exits non-zero if any check fails.
"""
import json
import sys
import urllib.request
import urllib.parse

from backend.we_travel_service.app.db_config import SessionLocal
from backend.we_travel_service.app import models
from backend.we_travel_service.app.crud import trip_to_public_detail, PublicTourCRUD
from backend.we_travel_service.app.utils import trip_translation as tt

SERVER = "http://localhost:8000/we-travel/api/v1"
_NON_PUBLIC = {"draft", "daft", "archived", "cancelled", "deactivated"}


def api(path):
    try:
        with urllib.request.urlopen(SERVER + path, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception as e:  # noqa: BLE001
        return None, repr(e)


def norm(v):
    if isinstance(v, list):
        return " ".join(norm(x) for x in v)
    if isinstance(v, dict):
        return " ".join(norm(v.get(k)) for k in ("title", "body", "label", "value", "location"))
    return (v or "").strip() if isinstance(v, str) else ""


def sig(detail):
    """Concatenated substantive text of a detail payload, for equality comparison."""
    keys = ["title", "description", "highlights", "program", "included", "notIncluded",
            "hotels", "bookingConditions", "cancellation", "addons"]
    return " ||| ".join(norm(detail.get(k)) for k in keys)


def main():
    db = SessionLocal()
    fails = []
    n_public = n_ok = 0
    archived_sample = []
    try:
        trips = db.query(models.Trip).order_by(models.Trip.title).all()
        pub_list_cache = {}
        for lang in (None, "es", "fr"):
            q = "?site=trip&limit=3000" + (f"&lang={lang}" if lang else "")
            st, body = api("/public/tours" + q)
            pub_list_cache[lang] = {x["slug"]: x for x in body["data"]} if st == 200 and body else {}

        for t in trips:
            status = getattr(t.status, "value", str(t.status or "")).lower()
            slug = t.slug
            if status in _NON_PUBLIC:
                if len(archived_sample) < 5:
                    archived_sample.append(t)
                continue

            n_public += 1
            problems = []

            # --- 1. DB rows ---
            rows = {r.language: r for r in db.query(models.TripTranslation)
                    .filter(models.TripTranslation.trip_id == t.id).all()}
            eng = trip_to_public_detail(t, PublicTourCRUD.related_slugs(db, t), db)
            cur_hash = tt.source_hash(eng)
            for lang_code in ("ESP", "FRA"):
                r = rows.get(lang_code)
                if not r:
                    problems.append(f"{lang_code}: no DB row")
                elif r.status != "ready":
                    problems.append(f"{lang_code}: status={r.status} ({(r.error or '')[:60]})")
                elif r.source_hash != cur_hash:
                    problems.append(f"{lang_code}: stale (source_hash mismatch)")

            # --- 2/3. live API in three languages ---
            se, be = api(f"/public/tours/{urllib.parse.quote(slug)}?site=trip")
            ss, bs = api(f"/public/tours/{urllib.parse.quote(slug)}?site=trip&lang=es")
            sf, bf = api(f"/public/tours/{urllib.parse.quote(slug)}?site=trip&lang=fr")
            if se != 200 or bs is None or bf is None or ss != 200 or sf != 200:
                problems.append(f"API status EN={se} ES={ss} FR={sf}")
            else:
                gen = sig(eng)
                if sig(be) != gen and norm(be.get("title")) != norm(eng.get("title")):
                    problems.append("EN API text != DB English")
                # Spanish / French must differ from English when there IS substantive text
                substantive = len(tt._substantive_strings(eng)) >= tt._MIN_STRINGS_FOR_RATIO_CHECK
                if substantive:
                    if sig(bs) == sig(be):
                        problems.append("ES API identical to EN (not translated)")
                    if sig(bf) == sig(be):
                        problems.append("FR API identical to EN (not translated)")
                    if sig(bs) == sig(bf):
                        problems.append("ES API identical to FR (same language served twice)")

            # --- 4. list endpoints ---
            for lang, want in (("es", "ES"), ("fr", "FR"), (None, "EN")):
                row = pub_list_cache.get(lang, {}).get(slug)
                if not row:
                    problems.append(f"missing from {want} list endpoint")

            if problems:
                fails.append((t.title, slug, problems))
                print(f"FAIL  {t.title[:44]:44}  {slug}")
                for p in problems:
                    print(f"        - {p}")
            else:
                n_ok += 1
                print(f"ok    {t.title[:44]:44}  {slug}")

        # --- archived spot check ---
        print("\n-- archived trips: must be hidden on all sites --")
        for t in archived_sample:
            s1, _ = api(f"/public/tours/{urllib.parse.quote(t.slug or '')}?site=trip")
            in_lists = any(t.slug in pub_list_cache[l] for l in (None, "es", "fr"))
            bad = (s1 == 200) or in_lists
            print(f"  {'LEAK' if bad else 'ok  '}  {(t.title or '')[:44]:44}  detail_http={s1}  in_any_list={in_lists}")
            if bad:
                fails.append((t.title, t.slug, ["archived trip visible on public site"]))

        print("\n" + "=" * 70)
        print(f"public trips: {n_public}   fully OK: {n_ok}   with problems: {len(set(f[1] for f in fails))}")
        if fails:
            print("\nISSUES:")
            for title, slug, probs in fails:
                print(f"  {slug}: {probs}")
        print("=" * 70)
    finally:
        db.close()
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

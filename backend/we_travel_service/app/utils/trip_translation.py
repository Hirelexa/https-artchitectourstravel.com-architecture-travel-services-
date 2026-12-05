"""One-time trip translation.

Generates and stores the Spanish / French versions of a trip's *translatable*
fields at publish time, so the public ES/FR sites read a stored translation
(``trip_translations`` table) instead of calling the translation API on every
request.

This is a thin layer on top of :func:`utils.translator.translate_trip_detail` —
the exact same field walk the existing on-the-fly path uses — from which it keeps
only the translatable keys. It does **not** change the English path, the public
API contract, or the existing translator; the on-the-fly translator stays as the
runtime fallback for any trip that has no stored translation yet.
"""
import copy
import hashlib
import json
import logging

from sqlalchemy.orm import Session

from .. import models
from .translator import translate_trip_detail

logger = logging.getLogger(__name__)

# Storage codes (match models.CmsSectionTranslation.language) <-> translator codes.
REQUIRED_LANGUAGES = ("ESP", "FRA")
_STORE_TO_PARAM = {"ESP": "es", "FRA": "fr"}
_PARAM_TO_STORE = {
    "es": "ESP", "esp": "ESP", "spanish": "ESP",
    "fr": "FRA", "fra": "FRA", "french": "FRA",
}

# Keys mutated by translator.translate_trip_detail / translate_trip_list_item.
_DETAIL_KEYS = [
    "title", "city", "country", "continent", "dates", "month", "price", "meta",
    "description", "program", "highlights", "hotels",
    "included", "notIncluded", "addons", "bookingConditions", "cancellation", "postBookingTasks",
    "descriptionHtml", "customParagraphs",
]
_LIST_KEYS = ["title", "city", "country", "continent", "dates", "month", "price", "meta"]

# Failure detection is result-based: after translating, compare substantive
# strings position-for-position with the English source. A language is only
# treated as "not translated" when there is a meaningful amount of text AND most
# of it came back byte-identical. Sparse trips (title + city only, no about /
# highlights / itinerary) have nothing meaningful to translate and are accepted
# as-is — the ES/FR site correctly shows the place names unchanged.
_UNCHANGED_FAIL_RATIO = 0.6
_SUBSTANTIVE_MIN_LEN = 20
_MIN_STRINGS_FOR_RATIO_CHECK = 4
# 'meta' rows are short UI-ish labels/values ("Customizable", "5 Days", "4-12")
# — still translated into the overlay, but not used to judge pass/fail.
_SUBSTANTIVE_KEYS = [k for k in _DETAIL_KEYS if k != "meta"]
_ITEM_TEXT_KEYS = ("title", "body", "location")


class TripTranslationError(RuntimeError):
    """Raised when a language version could not be produced (translation provider
    down, or too much of the output came back identical to the English source)."""


def normalize_language(lang):
    """Any of es/esp/spanish/fr/fra/french -> 'ESP' / 'FRA' (or None)."""
    if not lang:
        return None
    return _PARAM_TO_STORE.get(str(lang).strip().lower())


def _translatable_snapshot(detail: dict) -> dict:
    return {k: detail.get(k) for k in _DETAIL_KEYS}


def source_hash(detail: dict) -> str:
    snap = _translatable_snapshot(detail)
    return hashlib.sha256(
        json.dumps(snap, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def _english_detail(db: Session, trip: models.Trip) -> dict:
    # Imported here to avoid a circular import (crud imports models; this module
    # is imported from routers which import crud).
    from ..crud import trip_to_public_detail, PublicTourCRUD
    return trip_to_public_detail(trip, PublicTourCRUD.related_slugs(db, trip), db)


def _substantive_strings(detail: dict) -> list:
    """Every translatable string in the payload long enough that a real
    translation would almost always differ from the English source."""
    out = []
    for k in _SUBSTANTIVE_KEYS:
        v = detail.get(k)
        if isinstance(v, str):
            if len(v.strip()) >= _SUBSTANTIVE_MIN_LEN:
                out.append(v.strip())
        elif isinstance(v, list):
            for item in v:
                if isinstance(item, str):
                    if len(item.strip()) >= _SUBSTANTIVE_MIN_LEN:
                        out.append(item.strip())
                elif isinstance(item, dict):
                    for kk in _ITEM_TEXT_KEYS:
                        s = item.get(kk)
                        if isinstance(s, str) and len(s.strip()) >= _SUBSTANTIVE_MIN_LEN:
                            out.append(s.strip())
    return out


def _validate_translation(english: dict, translated: dict, store_lang: str) -> None:
    """Result-based failure check: compare substantive strings position-for-position
    (translate_trip_detail preserves order and shape). If most came back identical
    to English, the provider failed for this trip -> raise."""
    en = _substantive_strings(english)
    tr = _substantive_strings(translated)
    pairs = list(zip(en, tr))
    if len(pairs) < _MIN_STRINGS_FOR_RATIO_CHECK:
        return  # too little text to judge — accept (e.g. title + city only)
    unchanged = sum(1 for a, b in pairs if a == b)
    ratio = unchanged / len(pairs)
    if ratio >= _UNCHANGED_FAIL_RATIO:
        raise TripTranslationError(
            f"{store_lang}: {unchanged}/{len(pairs)} substantive fields "
            f"came back untranslated ({ratio:.0%}) — provider likely unavailable"
        )


def _all_translatable_strings(detail: dict) -> list:
    """Every string translate_trip_detail / translate_trip_list_item would touch
    — used to warm translation_cache in a few batched HTTP calls so the walk
    below is all cache hits."""
    vals = []
    for k in ("title", "city", "country", "continent", "dates", "month", "price"):
        v = detail.get(k)
        if isinstance(v, str) and v.strip():
            vals.append(v)
    for m in detail.get("meta") or []:
        if isinstance(m, dict):
            for kk in ("label", "value"):
                v = m.get(kk)
                if isinstance(v, str) and v.strip():
                    vals.append(v)
    d = detail.get("description")
    if isinstance(d, list):
        vals += [x for x in d if isinstance(x, str) and x.strip()]
    elif isinstance(d, str) and d.strip():
        vals.append(d)
    for day in detail.get("program") or []:
        if isinstance(day, dict):
            for kk in ("title", "body"):
                v = day.get(kk)
                if isinstance(v, str) and v.strip():
                    vals.append(v)
    for h in detail.get("hotels") or []:
        if isinstance(h, dict):
            for kk in ("title", "location"):
                v = h.get(kk)
                if isinstance(v, str) and v.strip():
                    vals.append(v)
    for k in ("highlights", "included", "notIncluded", "addons", "bookingConditions", "cancellation"):
        for x in detail.get(k) or []:
            if isinstance(x, str) and x.strip():
                vals.append(x)
    return vals


def build_overlay(db: Session, english_detail: dict, store_lang: str) -> dict:
    """Translate one language. Returns {field: translated value}; raises
    TripTranslationError if the result is not actually translated."""
    param_lang = _STORE_TO_PARAM[store_lang]
    # Warm translation_cache in bulk (few batched calls) so the per-string walk
    # in translate_trip_detail becomes all cache hits instead of hundreds of
    # sequential requests.
    try:
        from .translator import translate_texts_cached
        translate_texts_cached(db, _all_translatable_strings(english_detail), param_lang)
    except Exception:  # noqa: BLE001
        logger.exception("bulk pre-translate failed; falling back to per-string walk")
    translated = translate_trip_detail(db, copy.deepcopy(english_detail), param_lang)
    _validate_translation(english_detail, translated, store_lang)
    return {k: translated.get(k) for k in _DETAIL_KEYS if k in translated}


def _upsert(db: Session, trip_id: str, store_lang: str, *, content=None,
            s_hash=None, status: str, error=None):
    row = (
        db.query(models.TripTranslation)
        .filter(
            models.TripTranslation.trip_id == trip_id,
            models.TripTranslation.language == store_lang,
        )
        .first()
    )
    if row is None:
        row = models.TripTranslation(trip_id=trip_id, language=store_lang)
        db.add(row)
    if content is not None:
        row.content_json = json.dumps(content, ensure_ascii=False, default=str)
        row.source_hash = s_hash
    row.status = status
    row.error = error
    db.commit()
    return row


def regenerate_trip_translations(db: Session, trip: models.Trip,
                                 languages=REQUIRED_LANGUAGES) -> dict:
    """Translate + store every required language for ``trip``.

    Returns ``{store_lang: bool_ok}``. A language that fails is stored with
    status='failed' and never blocks the others; the caller decides what a
    partial result means (the publish route refuses to publish on any failure)."""
    english = _english_detail(db, trip)
    s_hash = source_hash(english)
    results = {}
    for store_lang in languages:
        try:
            overlay = build_overlay(db, english, store_lang)
            _upsert(db, trip.id, store_lang, content=overlay, s_hash=s_hash, status="ready")
            results[store_lang] = True
        except Exception as e:  # noqa: BLE001
            logger.error("Trip %s translation failed for %s: %s", trip.id, store_lang, e)
            _upsert(db, trip.id, store_lang, status="failed", error=str(e))
            results[store_lang] = False
    return results


def regenerate_trip_translations_by_id(trip_id: str):
    """Background-task entrypoint: opens its own session (the request session is
    gone by the time a BackgroundTask runs). Used after publishing (client
    feedback 05/12 #21: the trip is live before its ES/FR versions exist) and
    after an edit made the stored versions stale. When every language succeeds
    the trip's ``translations_ready`` flag is set; a failure leaves it as it was
    (False right after a publish) and is logged. Returns the per-language
    results, or None when the trip is gone / the run failed."""
    from ..db_config import SessionLocal
    db = SessionLocal()
    try:
        trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
        if not trip:
            return None
        results = regenerate_trip_translations(db, trip)
        if results and all(results.values()):
            trip.translations_ready = True
            db.commit()
        else:
            failed = [lang for lang, ok in (results or {}).items() if not ok]
            logger.warning("Trip %s published without stored translations for: %s "
                           "(sites translate on the fly; retry with POST /trips/%s/translations)",
                           trip_id, ", ".join(failed), trip_id)
        return results
    except Exception as e:  # noqa: BLE001
        logger.error("Background trip translation failed for %s: %s", trip_id, e)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None
    finally:
        db.close()


def list_trip_translations(db: Session, trip_id: str) -> list:
    rows = (
        db.query(models.TripTranslation)
        .filter(models.TripTranslation.trip_id == trip_id)
        .all()
    )
    return [
        {
            "language": r.language,
            "status": r.status,
            "error": r.error,
            "content": json.loads(r.content_json) if r.content_json else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        }
        for r in rows
    ]


def get_ready_overlay(db: Session, trip_id: str, lang, list_only: bool = False):
    """The stored translated fields for ``lang`` if a usable version exists
    (status 'ready' or 'stale'), else None -> caller falls back to the on-the-fly
    translator."""
    store_lang = normalize_language(lang)
    if not store_lang:
        return None
    row = (
        db.query(models.TripTranslation)
        .filter(
            models.TripTranslation.trip_id == trip_id,
            models.TripTranslation.language == store_lang,
            models.TripTranslation.status.in_(("ready", "stale")),
        )
        .first()
    )
    if not row or not row.content_json:
        return None
    try:
        overlay = json.loads(row.content_json)
    except (ValueError, TypeError):
        return None
    if list_only:
        return {k: overlay[k] for k in _LIST_KEYS if k in overlay}
    return overlay


def mark_stale_if_source_changed(db: Session, trip: models.Trip, background_tasks=None) -> bool:
    """After a trip edit: if the English translatable content changed, flag the
    stored ES/FR versions 'stale' and (if given BackgroundTasks) queue a refresh.
    The stale version keeps serving until the refresh lands."""
    rows = (
        db.query(models.TripTranslation)
        .filter(models.TripTranslation.trip_id == trip.id)
        .all()
    )
    if not rows:
        return False
    new_hash = source_hash(_english_detail(db, trip))
    if all((r.source_hash or "") == new_hash for r in rows):
        return False
    for r in rows:
        if r.status == "ready":
            r.status = "stale"
    db.commit()
    if background_tasks is not None:
        background_tasks.add_task(regenerate_trip_translations_by_id, trip.id)
    return True

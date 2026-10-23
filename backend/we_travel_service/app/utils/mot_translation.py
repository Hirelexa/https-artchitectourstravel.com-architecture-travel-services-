"""One-time & on-the-fly MOT (Make Your Own Trip) translation.

Generates and stores the Spanish / French versions of an MOT trip's translatable
fields (title, destination, country, summary, itinerary, highlights, addons,
booking conditions, cancellation terms, packages) in `mot_trip_translations` table,
matching the behavior of regular trips.
"""
import copy
import hashlib
import json
import logging
from typing import Optional

from sqlalchemy.orm import Session

from .. import models
from .translator import translate_texts_cached, SUPPORTED_LANGUAGES

logger = logging.getLogger(__name__)

REQUIRED_LANGUAGES = ("ESP", "FRA", "POR", "CAT")
_STORE_TO_PARAM = {"ESP": "es", "FRA": "fr", "POR": "pt", "CAT": "ca"}
_PARAM_TO_STORE = {
    "es": "ESP", "esp": "ESP", "spanish": "ESP",
    "fr": "FRA", "fra": "FRA", "french": "FRA",
    "pt": "POR", "por": "POR", "port": "POR", "portuguese": "POR",
    "ca": "CAT", "cat": "CAT", "catalan": "CAT",
}

_LIST_KEYS = ["title", "destination", "country", "summary"]


def normalize_language(lang: Optional[str]) -> Optional[str]:
    if not lang:
        return None
    return _PARAM_TO_STORE.get(str(lang).strip().lower())


def _extract_all_translatable_strings(detail: dict) -> list[str]:
    vals: list[str] = []
    for k in ("title", "destination", "country", "summary", "transportation"):
        v = detail.get(k)
        if isinstance(v, str) and v.strip():
            vals.append(v)
    for c in detail.get("booking_conditions") or []:
        if isinstance(c, str) and c.strip():
            vals.append(c)
    for c in detail.get("cancellation_terms") or []:
        if isinstance(c, str) and c.strip():
            vals.append(c)
    for c in detail.get("included") or []:
        if isinstance(c, str) and c.strip():
            vals.append(c)
    for c in detail.get("not_included") or []:
        if isinstance(c, str) and c.strip():
            vals.append(c)
    for p in detail.get("packages") or []:
        if isinstance(p, dict):
            for kk in ("name", "description"):
                v = p.get(kk)
                if isinstance(v, str) and v.strip():
                    vals.append(v)
    for day in detail.get("itinerary") or []:
        if isinstance(day, dict):
            for kk in ("title", "body"):
                v = day.get(kk)
                if isinstance(v, str) and v.strip():
                    vals.append(v)
    for h in detail.get("highlights") or []:
        if isinstance(h, dict):
            for kk in ("title", "description"):
                v = h.get(kk)
                if isinstance(v, str) and v.strip():
                    vals.append(v)
    for a in detail.get("addons") or []:
        if isinstance(a, dict):
            for kk in ("title", "description"):
                v = a.get(kk)
                if isinstance(v, str) and v.strip():
                    vals.append(v)
    return vals


def source_hash(detail: dict) -> str:
    strings = _extract_all_translatable_strings(detail)
    return hashlib.sha256(json.dumps(strings, sort_keys=True).encode("utf-8")).hexdigest()


def build_mot_overlay(db: Session, english_detail: dict, store_lang: str) -> dict:
    param_lang = _STORE_TO_PARAM.get(store_lang, "es")
    strings = _extract_all_translatable_strings(english_detail)
    t_map = translate_texts_cached(db, strings, param_lang)

    def _t(val):
        if not val or not isinstance(val, str):
            return val
        return t_map.get(val, val)

    overlay: dict = {}
    for k in ("title", "destination", "country", "summary", "transportation"):
        if k in english_detail and english_detail[k] is not None:
            overlay[k] = _t(english_detail[k])

    if "booking_conditions" in english_detail:
        overlay["booking_conditions"] = [_t(c) for c in (english_detail.get("booking_conditions") or [])]

    if "cancellation_terms" in english_detail:
        overlay["cancellation_terms"] = [_t(c) for c in (english_detail.get("cancellation_terms") or [])]

    if "packages" in english_detail and english_detail["packages"]:
        overlay["packages"] = [
            {
                **p,
                "name": _t(p.get("name")),
                "description": _t(p.get("description")),
            }
            for p in english_detail["packages"]
        ]

    if "itinerary" in english_detail and english_detail["itinerary"]:
        overlay["itinerary"] = [
            {
                **d,
                "title": _t(d.get("title")),
                "body": _t(d.get("body")),
            }
            for d in english_detail["itinerary"]
        ]

    if "highlights" in english_detail and english_detail["highlights"]:
        overlay["highlights"] = [
            {
                **h,
                "title": _t(h.get("title")),
                "description": _t(h.get("description")),
            }
            for h in english_detail["highlights"]
        ]

    if "addons" in english_detail and english_detail["addons"]:
        overlay["addons"] = [
            {
                **a,
                "title": _t(a.get("title")),
                "description": _t(a.get("description")),
            }
            for a in english_detail["addons"]
        ]

    return overlay


def _upsert(db: Session, config_id: str, store_lang: str, *, content=None,
            s_hash=None, status: str, error=None):
    row = (
        db.query(models.MOTTripTranslation)
        .filter(
            models.MOTTripTranslation.config_id == config_id,
            models.MOTTripTranslation.language == store_lang,
        )
        .first()
    )
    if row is None:
        row = models.MOTTripTranslation(config_id=config_id, language=store_lang)
        db.add(row)
    if content is not None:
        row.content_json = json.dumps(content, ensure_ascii=False, default=str)
        row.source_hash = s_hash
    row.status = status
    row.error = error
    db.commit()
    return row


def regenerate_mot_trip_translations(db: Session, cfg: models.MOTTripConfig,
                                     languages=REQUIRED_LANGUAGES) -> dict:
    from ..mot_service import serialize_trip
    english = serialize_trip(cfg)
    s_hash = source_hash(english)
    results = {}
    for store_lang in languages:
        try:
            overlay = build_mot_overlay(db, english, store_lang)
            _upsert(db, cfg.id, store_lang, content=overlay, s_hash=s_hash, status="ready")
            results[store_lang] = True
        except Exception as e:  # noqa: BLE001
            logger.error("MOT Trip %s translation failed for %s: %s", cfg.id, store_lang, e)
            _upsert(db, cfg.id, store_lang, status="failed", error=str(e))
            results[store_lang] = False
    return results


def get_ready_mot_overlay(db: Session, config_id: str, lang: str,
                          list_only: bool = False) -> Optional[dict]:
    store_lang = normalize_language(lang)
    if not store_lang:
        return None
    row = (
        db.query(models.MOTTripTranslation)
        .filter(
            models.MOTTripTranslation.config_id == config_id,
            models.MOTTripTranslation.language == store_lang,
            models.MOTTripTranslation.status.in_(("ready", "stale")),
        )
        .first()
    )
    if not row or not row.content_json:
        return None
    try:
        content = json.loads(row.content_json)
        if list_only:
            return {k: content[k] for k in _LIST_KEYS if k in content}
        return content
    except Exception:  # noqa: BLE001
        return None


def translate_mot_trip_detail(db: Session, detail: dict, lang: str) -> dict:
    store_lang = normalize_language(lang)
    if not store_lang:
        return detail
    overlay = build_mot_overlay(db, detail, store_lang)
    return {**detail, **overlay}


def translate_mot_trip_list_item(db: Session, item: dict, lang: str) -> dict:
    store_lang = normalize_language(lang)
    if not store_lang:
        return item
    param_lang = _STORE_TO_PARAM.get(store_lang, "es")
    strings = [item.get(k) for k in _LIST_KEYS if isinstance(item.get(k), str) and item.get(k).strip()]
    t_map = translate_texts_cached(db, strings, param_lang)
    out = copy.deepcopy(item)
    for k in _LIST_KEYS:
        if k in out and isinstance(out[k], str):
            out[k] = t_map.get(out[k], out[k])
    return out


def list_mot_trip_translations(db: Session, config_id: str) -> list:
    rows = (
        db.query(models.MOTTripTranslation)
        .filter(models.MOTTripTranslation.config_id == config_id)
        .all()
    )
    return [
        {
            "language": r.language,
            "status": r.status,
            "error": r.error,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        }
        for r in rows
    ]

"""JSON-aware machine translation of CMS texts (client feedback 05/12 #9, #10).

Some CMS item bodies are not prose but a JSON structure — the Trips website
menu (CMS page ``global-header``, section ``main_menu``) stores each top-level
entry's sub-menu as ``[{"label": ..., "to": ..., "hash": ..., "search": ...}]``.
The ES/FR versions used to be produced by machine-translating that whole JSON
string, URLs included, so the live Spanish / French menus linked to
``/viajes/próximas-salidas``, ``/haz tu propio viaje``… (404).

Rules (shared contract C3):

* a body that parses as JSON (list / dict) is translated value by value: only
  the string values of ``label`` / ``title`` keys are machine translated;
  ``to``, ``hash``, ``search``, URLs and every other value are copied as-is.
  Plain-text bodies are translated as before.
* when the English body of such an item changes, the ES/FR bodies are rebuilt
  from the English structure. An entry keeps its existing translated label
  when an entry with the same (``to``, ``hash``) existed in that language AND
  its English label did not change; otherwise the label is machine translated.
* a value that is only a URL / path (``/trips``, ``#newsletter``,
  ``https://…``) is never machine translated.

``repair_main_menu_translations`` is the idempotent startup repair of the
menu rows already damaged in production (root ``main.py`` lifespan).
"""
from __future__ import annotations

import copy
import json
import logging
import re
from typing import Callable, Optional

logger = logging.getLogger(__name__)

TRANSLATABLE_KEYS = ("label", "title")
# Language-independent keys of a menu entry, copied from English by the repair.
MENU_URL_KEYS = ("to", "hash", "search")
MENU_PAGE_SLUG = "global-header"
MENU_SECTION_KEY = "main_menu"
OTHER_LANGUAGES = ("ESP", "FRA")

_URL_ONLY = re.compile(r"^\s*(?:/|#|\?|https?://|mailto:|tel:|www\.)\S*\s*$", re.IGNORECASE)
# QA 12/12 batch 2: other values that are not words — never machine
# translated either: an email address, a phone number, a licence / reference
# code (GC-002148), a figure ("15%", "28.5M", "8").
_NOT_WORDS = re.compile(
    r"^\s*(?:[\w.+-]+@[\w-]+(?:\.[\w-]+)+(?:[\s,;]+[\w.+-]+@[\w-]+(?:\.[\w-]+)+)*"  # email(s)
    r"|\+?[\d][\d\s().\-/]{5,}"  # phone number
    r"|[A-Z]{1,4}-\d{3,}"  # licence / reference code
    r"|[\d.,:%+\-–/\s]+[A-Za-z]?)\s*$"  # figure
)
# {name}, {email}, {licence}, {year}, {n}, {title}… filled in by the website /
# the emails: kept as they are inside translated text.
_PLACEHOLDER = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")

Translate = Callable[[str, str], str]


def looks_like_url(value) -> bool:
    """True for a bare URL / site path / anchor (never machine translated)."""
    return isinstance(value, str) and bool(_URL_ONLY.match(value))


def is_untranslatable(value) -> bool:
    """A URL, path, email, phone number, code or figure: copied, never translated."""
    return isinstance(value, str) and bool(_URL_ONLY.match(value) or _NOT_WORDS.match(value))


def _translate_keeping_placeholders(text: str, lang: str, base: Translate) -> str:
    """Machine translation that keeps {placeholders} exactly as written."""
    found = _PLACEHOLDER.findall(text)
    if not found:
        return base(text, lang)
    marked = text
    for i, ph in enumerate(found):
        marked = marked.replace(ph, f"[[{i}]]", 1)
    out = base(marked, lang)
    if isinstance(out, str) and all(f"[[{i}]]" in out for i in range(len(found))):
        for i, ph in enumerate(found):
            out = out.replace(f"[[{i}]]", ph, 1)
        return out
    # The provider dropped a marker: translate the text between placeholders.
    parts = _PLACEHOLDER.split(text)
    pieces = []
    for i, part in enumerate(parts):
        pieces.append(base(part, lang) if part.strip() else part)
        if i < len(found):
            pieces.append(found[i])
    return "".join(pieces)


def _default_translate(text: str, lang: str) -> str:
    from . import translator

    return translator.translate_text(text, lang)


def make_translator(translate: Optional[Translate] = None) -> Translate:
    """Memoised translate(text, lang) that never sends a URL / blank text.
    Falls back to the original text when the provider raises."""
    base = translate or _default_translate
    cache: dict = {}

    def _mt(text, lang):
        if not isinstance(text, str) or not text.strip() or is_untranslatable(text):
            return text
        key = (text, lang)
        if key not in cache:
            try:
                out = _translate_keeping_placeholders(text, lang, base)
            except Exception as exc:  # noqa: BLE001 - a failed MT keeps the source text
                logger.warning("CMS machine translation to %s failed: %s", lang, exc)
                out = text
            cache[key] = out if isinstance(out, str) else text
        return cache[key]

    return _mt


def parse_json_body(body):
    """The parsed list / dict when ``body`` is a JSON structure, else None."""
    if not isinstance(body, str):
        return None
    stripped = body.strip()
    if not stripped or stripped[0] not in "[{":
        return None
    try:
        value = json.loads(stripped)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, (list, dict)) else None


def _dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def translate_json_value(value, lang: str, translate: Translate):
    """Copy of ``value`` with only ``label`` / ``title`` strings translated."""
    if isinstance(value, dict):
        out = {}
        for key, val in value.items():
            if key in TRANSLATABLE_KEYS and isinstance(val, str):
                out[key] = translate(val, lang)
            else:
                out[key] = translate_json_value(val, lang, translate)
        return out
    if isinstance(value, list):
        return [translate_json_value(v, lang, translate) for v in value]
    return copy.deepcopy(value)


def translate_cms_text(text, lang: str, translate: Optional[Translate] = None):
    """Machine translation of a CMS title / subtitle: URLs stay unchanged."""
    return make_translator(translate)(text, lang)


def translate_cms_body(body, lang: str, translate: Optional[Translate] = None):
    """Machine translation of a CMS body: JSON bodies label-by-label (URLs and
    other values copied), plain text as a whole."""
    mt = make_translator(translate)
    parsed = parse_json_body(body)
    if parsed is None:
        return mt(body, lang)
    return _dumps(translate_json_value(parsed, lang, mt))


def _entry_key(entry: dict, index: int):
    if "to" in entry or "hash" in entry:
        return ("url", str(entry.get("to") or "").strip(), str(entry.get("hash") or "").strip())
    return ("index", index)


def _queues(entries) -> dict:
    out: dict = {}
    if isinstance(entries, list):
        for i, e in enumerate(entries):
            if isinstance(e, dict):
                out.setdefault(_entry_key(e, i), []).append(e)
    return out


def _keep_translation(new_eng, old_eng, old_other) -> bool:
    """The existing translated string is kept when the English source did not
    change and the stored translation is a real one (not empty, not the English
    text a failed machine translation left behind)."""
    return (
        isinstance(old_other, str)
        and bool(old_other.strip())
        and old_eng == new_eng
        and old_other != new_eng
    )


def _rebuild(new, old_eng, old_other, lang: str, mt: Translate):
    if isinstance(new, dict):
        eng = old_eng if isinstance(old_eng, dict) else {}
        oth = old_other if isinstance(old_other, dict) else {}
        out = {}
        for key, val in new.items():
            if key in TRANSLATABLE_KEYS and isinstance(val, str):
                prev_eng, prev_oth = eng.get(key), oth.get(key)
                out[key] = prev_oth if (key in eng and _keep_translation(val, prev_eng, prev_oth)) else mt(val, lang)
            else:
                out[key] = _rebuild(val, eng.get(key), oth.get(key), lang, mt)
        return out
    if isinstance(new, list):
        eng_q, oth_q = _queues(old_eng), _queues(old_other)
        out = []
        for i, entry in enumerate(new):
            if isinstance(entry, dict):
                key = _entry_key(entry, i)
                prev_eng = eng_q[key].pop(0) if eng_q.get(key) else None
                prev_oth = oth_q[key].pop(0) if oth_q.get(key) else None
                if prev_eng is None or prev_oth is None:
                    out.append(translate_json_value(entry, lang, mt))
                else:
                    out.append(_rebuild(entry, prev_eng, prev_oth, lang, mt))
            else:
                out.append(translate_json_value(entry, lang, mt))
        return out
    return copy.deepcopy(new)


def rebuild_translated_body(new_eng_body, old_eng_body, old_other_body, lang: str,
                            translate: Optional[Translate] = None):
    """ES/FR body after the English body of an item was saved.

    JSON bodies are rebuilt from the new English structure, keeping translated
    labels whose entry (same ``to`` / ``hash``) and English label are unchanged.
    Plain text: the stored translation is kept when the English text did not
    change, else it is machine translated."""
    mt = make_translator(translate)
    new = parse_json_body(new_eng_body)
    if new is None:
        if _keep_translation(new_eng_body, old_eng_body, old_other_body):
            return old_other_body
        return mt(new_eng_body, lang)
    return _dumps(_rebuild(new, parse_json_body(old_eng_body), parse_json_body(old_other_body), lang, mt))


def retranslate_text(new_eng, old_eng, old_other, lang: str, translate: Optional[Translate] = None):
    """ES/FR title / subtitle after an English save: kept when the English text
    did not change, else machine translated (URLs never)."""
    if _keep_translation(new_eng, old_eng, old_other):
        return old_other
    return make_translator(translate)(new_eng, lang)


# ── Startup repair of the live menu (idempotent, never raises) ───────────────
def repair_main_menu_translations(db) -> dict:
    """For every item of ``global-header`` / ``main_menu``:

    * each ESP/FRA translation whose body is a JSON list of the same length as
      the English list gets ``to`` / ``hash`` / ``search`` copied from English
      by index (a key English does not have is removed);
    * the item's link (parent ``link_url``, else the English row's) is copied to
      the parent and to every translation row.

    Returns counters. Commits only when something changed."""
    from . import models

    stats = {"items": 0, "bodies_fixed": 0, "links_fixed": 0, "skipped": 0}
    page = db.query(models.CmsPage).filter(models.CmsPage.slug == MENU_PAGE_SLUG).first()
    if page is None:
        return stats
    section = (
        db.query(models.CmsSection)
        .filter(models.CmsSection.page_id == page.id, models.CmsSection.section_key == MENU_SECTION_KEY)
        .first()
    )
    if section is None:
        return stats
    changed = False
    for item in section.items:
        stats["items"] += 1
        rows = (
            db.query(models.CmsSectionItemTranslation)
            .filter(models.CmsSectionItemTranslation.item_id == item.id)
            .all()
        )
        by_lang = {str(r.language or "").upper(): r for r in rows}
        eng = by_lang.get("ENG")

        link = item.link_url or (eng.link_url if eng is not None else None)
        if link:
            if item.link_url != link:
                item.link_url = link
                stats["links_fixed"] += 1
                changed = True
            for row in rows:
                if row.link_url != link:
                    row.link_url = link
                    stats["links_fixed"] += 1
                    changed = True

        eng_body = eng.body if (eng is not None and eng.body is not None) else item.body
        eng_list = parse_json_body(eng_body)
        if not isinstance(eng_list, list):
            continue
        for lang in OTHER_LANGUAGES:
            row = by_lang.get(lang)
            if row is None or row.body is None:
                continue
            other = parse_json_body(row.body)
            if not isinstance(other, list) or len(other) != len(eng_list):
                stats["skipped"] += 1
                logger.warning("Menu repair: %s sub-menu of item %s does not match the English list; left as is", lang, item.id)
                continue
            fixed = []
            body_changed = False
            for src, dst in zip(eng_list, other):
                if not isinstance(src, dict) or not isinstance(dst, dict):
                    fixed.append(dst)
                    continue
                dst = dict(dst)
                for key in MENU_URL_KEYS:
                    if key in src:
                        if dst.get(key) != src[key] or key not in dst:
                            dst[key] = copy.deepcopy(src[key])
                            body_changed = True
                    elif key in dst:
                        dst.pop(key)
                        body_changed = True
                fixed.append(dst)
            if body_changed:
                row.body = _dumps(fixed)
                stats["bodies_fixed"] += 1
                changed = True
    if changed:
        db.commit()
    return stats


def run_main_menu_repair(session_factory=None) -> Optional[dict]:
    """Startup entry point (root main.py lifespan): own session, logs only."""
    try:
        if session_factory is None:
            from .db_config import SessionLocal as session_factory  # noqa: N813
        db = session_factory()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[Warning] Trips menu URL repair could not open a session: %s", exc)
        return None
    try:
        stats = repair_main_menu_translations(db)
        if stats.get("bodies_fixed") or stats.get("links_fixed"):
            logger.warning("Trips menu URL repair applied: %s", stats)
        return stats
    except Exception as exc:  # noqa: BLE001 - never block startup
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        logger.warning("[Warning] Trips menu URL repair failed: %s", exc)
        return None
    finally:
        db.close()

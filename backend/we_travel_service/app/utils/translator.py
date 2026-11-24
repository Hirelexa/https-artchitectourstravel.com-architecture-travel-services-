import hashlib
import requests
import urllib.parse
from sqlalchemy.orm import Session
from .. import models
import logging

logger = logging.getLogger(__name__)

SUPPORTED_LANGUAGES = {
    "french": "fr",
    "fr": "fr",
    "fra": "fr",
    "spanish": "es",
    "es": "es",
    "esp": "es",
    "german": "de",
    "de": "de",
    "deu": "de",
    "italian": "it",
    "it": "it",
    "ita": "it",
    "portuguese": "pt",
    "pt": "pt",
    "port": "pt",
    "catalan": "ca",
    "ca": "ca",
    "cat": "ca",
    "english": "en",
    "en": "en",
    "eng": "en",
}

def get_text_hash(text: str, target_lang: str) -> str:
    combined = f"{text.strip()}|||{target_lang.strip().lower()}"
    return hashlib.sha256(combined.encode("utf-8")).hexdigest()

# Substrings that mark an MT *error message* returned in place of a translation
# (MyMemory does this for >500-char queries, invalid pairs, quota, etc.). Any
# candidate translation containing one of these is rejected and never cached —
# older code without this guard left ~500 such strings in translation_cache.
_MT_ERROR_MARKERS = (
    "QUERY LENGTH LIMIT",
    "MYMEMORY WARNING",
    "MAX ALLOWED QUERY",
    "PLEASE SELECT TWO DISTINCT LANGUAGES",
    "INVALID LANGUAGE PAIR",
    "'EN' IS AN INVALID",
    "IS AN INVALID SOURCE LANGUAGE",
    "YOU USED ALL AVAILABLE FREE TRANSLATIONS",
)
# MyMemory rejects queries longer than this many characters.
_MYMEMORY_MAX_CHARS = 480


def _is_mt_error(s) -> bool:
    if not s or not isinstance(s, str):
        return False
    u = s.strip().upper()
    return any(m in u for m in _MT_ERROR_MARKERS)


def _provider_google_at(text: str, tl: str):
    # Same Google endpoint the original code used, but client=at instead of the
    # heavily-throttled client=gtx (which now returns HTTP 429 for server IPs).
    url = (
        "https://translate.googleapis.com/translate_a/single"
        f"?client=at&sl=en&tl={tl}&dt=t&q={urllib.parse.quote(text)}"
    )
    r = requests.get(url, timeout=8, verify=False)
    if r.status_code == 200:
        parts = r.json()[0]
        return "".join(p[0] for p in parts if p and p[0]) or None
    return None


def _provider_google_clients5(text: str, tl: str):
    r = requests.get(
        "https://clients5.google.com/translate_a/t",
        params={"client": "dict-chrome-ex", "sl": "en", "tl": tl, "q": text},
        timeout=8, verify=False, headers={"User-Agent": "Mozilla/5.0"},
    )
    if r.status_code == 200:
        j = r.json()
        if isinstance(j, list) and j:
            v = j[0]
            return (v if isinstance(v, str) else (v[0] if isinstance(v, (list, tuple)) and v else None)) or None
    return None


def _provider_mymemory(text: str, tl: str):
    if len(text) > _MYMEMORY_MAX_CHARS:
        return None  # MyMemory would just return "QUERY LENGTH LIMIT EXCEEDED"
    r = requests.get(
        "https://api.mymemory.translated.net/get",
        params={"q": text, "langpair": f"en|{tl}"}, timeout=10,
    )
    if r.status_code == 200:
        body = r.json() or {}
        if str(body.get("responseStatus")) not in ("200", "None"):
            return None
        out = (body.get("responseData") or {}).get("translatedText")
        if out and not _is_mt_error(out):
            return out
    return None


# clients5 first: translate.googleapis.com (client=at / gtx) now 429s under any
# sustained load, clients5 stays up. google_at kept as a secondary.
_PROVIDERS = (_provider_google_clients5, _provider_google_at, _provider_mymemory)

_BATCH_MAX = 20
_BATCH_URL = "https://clients5.google.com/translate_a/t"


def translate_batch_via_api(texts: list, target_lang_code: str):
    """Translate many strings in ONE request via clients5 multi-`q` (returns a
    JSON array aligned to the inputs). Returns a list the same length as `texts`,
    with None for any element that could not be translated. Falls back to
    per-string for a chunk whose shape doesn't come back as expected.
    """
    if not texts:
        return []
    try:
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    except Exception:  # noqa: BLE001
        pass
    out = [None] * len(texts)
    for start in range(0, len(texts), _BATCH_MAX):
        chunk = texts[start:start + _BATCH_MAX]
        got = None
        try:
            params = [("client", "dict-chrome-ex"), ("sl", "en"), ("tl", target_lang_code)]
            params += [("q", t) for t in chunk]
            r = requests.get(params=params, url=_BATCH_URL, timeout=25, verify=False,
                             headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 200:
                j = r.json()
                if isinstance(j, list):
                    if len(chunk) == 1 and j:
                        v = j[0]
                        got = [v if isinstance(v, str) else (v[0] if isinstance(v, (list, tuple)) and v else None)]
                    elif len(j) == len(chunk) and all(isinstance(x, str) for x in j):
                        got = j
        except Exception as e:  # noqa: BLE001
            logger.warning("translate_batch chunk failed: %s", e)
        if not got:
            got = [translate_text_via_api(t, target_lang_code) for t in chunk]
        for i, v in enumerate(got):
            out[start + i] = v if (v and v.strip() and not _is_mt_error(v)) else None
    return out


def translate_texts_cached(db: Session, texts, lang: str | None) -> dict:
    """Bulk translate + cache. Returns {source_text: translated_or_source}.

    Cache hits are served from translation_cache; misses are batched into a few
    HTTP calls (translate_batch_via_api) and then cached. A miss that still can't
    be translated maps to its source text and is NOT cached (same failure policy
    as translate_text)."""
    result = {}
    lang_clean = (lang or "").strip().lower()
    code = SUPPORTED_LANGUAGES.get(lang_clean)
    uniq = []
    seen = set()
    for t in texts:
        if isinstance(t, str) and t.strip() and t not in seen:
            seen.add(t)
            uniq.append(t)
    if not code or code == "en":
        return {t: t for t in uniq}

    misses = []
    for t in uniq:
        tc = t.strip()
        h = get_text_hash(tc, code)
        try:
            cached = db.query(models.TranslationCache).filter(models.TranslationCache.text_hash == h).first()
        except Exception:  # noqa: BLE001
            cached = None
        if cached:
            result[t] = cached.translated_text
        else:
            misses.append((t, tc, h))

    if misses:
        outs = translate_batch_via_api([tc for _, tc, _ in misses], code)
        for (orig, tc, h), o in zip(misses, outs):
            if o and o.strip() and not _is_mt_error(o):
                result[orig] = o
                try:
                    db.add(models.TranslationCache(
                        text_hash=h, source_text=tc, target_lang=code, translated_text=o))
                    db.commit()
                except Exception:  # noqa: BLE001
                    db.rollback()
            else:
                result[orig] = orig  # unresolved — return source, do not cache
    return result


def translate_text_via_api(text: str, target_lang_code: str):
    """Translate via the first provider that answers. Returns the translated
    string, or **None** if every provider failed.

    Returning None (rather than the source text) is important: it lets
    translate_text() avoid writing an untranslated English string into
    translation_cache — that silent failure-caching is what previously froze the
    ES/FR pages on English text during Google outages.
    """
    if not text or not text.strip():
        return text
    try:
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    except Exception:  # noqa: BLE001
        pass
    for provider in _PROVIDERS:
        try:
            out = provider(text, target_lang_code)
        except Exception as e:  # noqa: BLE001
            logger.warning("translate provider %s failed: %s", getattr(provider, "__name__", provider), e)
            out = None
        if out and out.strip() and not _is_mt_error(out):
            return out
    logger.error("All translation providers failed for %r -> %s", text[:60], target_lang_code)
    return None

def translate_text(db: Session, text: str, lang: str | None) -> str:
    if not text or not lang:
        return text

    lang_clean = lang.strip().lower()
    target_code = SUPPORTED_LANGUAGES.get(lang_clean)
    if not target_code or target_code == "en":
        return text

    text_clean = text.strip()
    if not text_clean:
        return text

    h = get_text_hash(text_clean, target_code)

    # 1. Query Database Cache
    try:
        cached = db.query(models.TranslationCache).filter(models.TranslationCache.text_hash == h).first()
        if cached:
            return cached.translated_text
    except Exception as e:
        logger.error(f"Failed to query translation cache: {e}")
        cached = None

    # 2. Call Translation Service
    translated = translate_text_via_api(text_clean, target_code)
    if not translated or _is_mt_error(translated):
        # Every provider failed (or returned an MT error message). Return the
        # source unchanged so the caller still renders, but DO NOT cache it —
        # caching English (or an error string) as the "translation" is what
        # previously froze ES/FR pages on the wrong text permanently.
        return text

    # 3. Store to Cache
    try:
        new_cache = models.TranslationCache(
            text_hash=h,
            source_text=text_clean,
            target_lang=target_code,
            translated_text=translated
        )
        db.add(new_cache)
        db.commit()
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to cache translation: {e}")

    return translated

# Model Translation Helpers
def translate_destination(db: Session, dest: dict, lang: str | None) -> dict:
    if not lang:
        return dest
    dest["name"] = translate_text(db, dest.get("name"), lang)
    dest["country"] = translate_text(db, dest.get("country"), lang)
    dest["continent"] = translate_text(db, dest.get("continent"), lang)
    dest["description"] = translate_text(db, dest.get("description"), lang)
    return dest

def translate_trip_list_item(db: Session, trip: dict, lang: str | None) -> dict:
    if not lang:
        return trip
    trip["title"] = translate_text(db, trip.get("title"), lang)
    trip["city"] = translate_text(db, trip.get("city"), lang)
    trip["country"] = translate_text(db, trip.get("country"), lang)
    trip["continent"] = translate_text(db, trip.get("continent"), lang)
    trip["dates"] = translate_text(db, trip.get("dates"), lang)
    trip["month"] = translate_text(db, trip.get("month"), lang)
    trip["price"] = translate_text(db, trip.get("price"), lang)

    if "meta" in trip and isinstance(trip["meta"], list):
        for m in trip["meta"]:
            if isinstance(m, dict):
                m["label"] = translate_text(db, m.get("label"), lang)
                m["value"] = translate_text(db, m.get("value"), lang)
    return trip

_TASK_TRANSLATIONS = {
    "es": {
        "Participant information": "Información de los participantes",
        "Passport document picture": "Foto del documento de pasaporte",
        "Right after checkout": "Justo después del pago",
        "Tell us about you": "Cuéntanos sobre ti",
        "What is your relation with architecture ?": "¿Cuál es su relación con la arquitectura?",
        "I am an active Architect": "Soy un arquitecto en activo",
        "I am a retired Architect": "Soy un arquitecto jubilado",
        "I am an Architecture lover": "Soy un amante de la arquitectura",
        "What is your highlight of the itinerary ?": "¿Cuál es su momento destacado del itinerario?",
        "Are you confortable in english ?": "¿Se siente cómodo en inglés?",
        "English is not a problem for me": "El inglés no es un problema para mí",
        "I can understand english": "Puedo entender inglés",
        "Not at all": "Para nada",
        "Tell us about your health": "Cuéntanos sobre tu salud",
        "Do you have mobility difficulties ?": "¿Tiene dificultades de movilidad?",
        "Do you have any dietary restrictions ?": "¿Tiene alguna restricción dietética?",
        "Do you have any health problems ?": "¿Tiene algún problema de salud?",
        "Do you want to share an emergency contact ?": "¿Desea compartir un contacto de emergencia?",
    },
    "fr": {
        "Participant information": "Informations sur les participants",
        "Passport document picture": "Photo du passeport",
        "Right after checkout": "Juste après la réservation",
        "Tell us about you": "Parlez-nous de vous",
        "What is your relation with architecture ?": "Quelle est votre relation avec l'architecture ?",
        "I am an active Architect": "Je suis un architecte en activité",
        "I am a retired Architect": "Je suis un architecte à la retraite",
        "I am an Architecture lover": "Je suis un passionné d'architecture",
        "What is your highlight of the itinerary ?": "Quel est votre coup de cœur de l'itinéraire ?",
        "Are you confortable in english ?": "Êtes-vous à l'aise en anglais ?",
        "English is not a problem for me": "L'anglais n'est pas un problème pour moi",
        "I can understand english": "Je comprends l'anglais",
        "Not at all": "Pas du tout",
        "Tell us about your health": "Parlez-nous de votre santé",
        "Do you have mobility difficulties ?": "Avez-vous des difficultés de mobilité ?",
        "Do you have any dietary restrictions ?": "Avez-vous des restrictions alimentaires ?",
        "Do you have any health problems ?": "Avez-vous des problèmes de santé ?",
        "Do you want to share an emergency contact ?": "Souhaitez-vous partager un contact d'urgence ?",
    },
}

def translate_task_string(db: Session, text: str | None, lang: str | None) -> str | None:
    if not text or not lang:
        return text
    target = SUPPORTED_LANGUAGES.get(lang.lower(), lang.lower())
    match = _TASK_TRANSLATIONS.get(target, {}).get(text.strip())
    if match:
        return match
    return translate_text(db, text, lang)

def translate_post_booking_tasks(db: Session, tasks: list, lang: str | None) -> list:
    if not lang or not tasks:
        return tasks
    translated_tasks = []
    for task in tasks:
        if isinstance(task, dict):
            t_copy = dict(task)
            t_copy["title"] = translate_task_string(db, task.get("title"), lang)
            t_copy["subtitle"] = translate_task_string(db, task.get("subtitle"), lang)
            t_copy["dueText"] = translate_task_string(db, task.get("dueText"), lang)
            if "questions" in task and isinstance(task["questions"], list):
                translated_qs = []
                for q in task["questions"]:
                    if isinstance(q, dict):
                        q_copy = dict(q)
                        q_copy["label"] = translate_task_string(db, q.get("label"), lang)
                        if "options" in q and isinstance(q["options"], list):
                            q_copy["options"] = [translate_task_string(db, opt, lang) for opt in q["options"]]
                        translated_qs.append(q_copy)
                    else:
                        translated_qs.append(q)
                t_copy["questions"] = translated_qs
            translated_tasks.append(t_copy)
        else:
            translated_tasks.append(task)
    return translated_tasks

def translate_trip_detail(db: Session, trip: dict, lang: str | None) -> dict:
    if not lang:
        return trip
    trip = translate_trip_list_item(db, trip, lang)

    if "description" in trip:
        if isinstance(trip["description"], list):
            trip["description"] = [translate_text(db, line, lang) for line in trip["description"]]
        elif isinstance(trip["description"], str):
            trip["description"] = translate_text(db, trip["description"], lang)

    if "program" in trip and isinstance(trip["program"], list):
        for day in trip["program"]:
            if isinstance(day, dict):
                day["title"] = translate_text(db, day.get("title"), lang)
                day["body"] = translate_text(db, day.get("body"), lang)

    if "highlights" in trip and isinstance(trip["highlights"], list):
        trip["highlights"] = [translate_text(db, h, lang) for h in trip["highlights"]]

    if "hotels" in trip and isinstance(trip["hotels"], list):
        for hotel in trip["hotels"]:
            if isinstance(hotel, dict):
                hotel["title"] = translate_text(db, hotel.get("title"), lang)
                hotel["location"] = translate_text(db, hotel.get("location"), lang)

    for field in ["bookingConditions", "cancellation", "included", "notIncluded", "addons"]:
        if field in trip and isinstance(trip[field], list):
            trip[field] = [translate_text(db, item, lang) for item in trip[field]]

    if "postBookingTasks" in trip and isinstance(trip["postBookingTasks"], list):
        trip["postBookingTasks"] = translate_post_booking_tasks(db, trip["postBookingTasks"], lang)

    if trip.get("descriptionHtml"):
        from .rich_text import translate_html
        trip["descriptionHtml"] = translate_html(db, trip["descriptionHtml"], lang)

    if isinstance(trip.get("customParagraphs"), list) and trip["customParagraphs"]:
        trip["customParagraphs"] = translate_custom_paragraphs(db, trip["customParagraphs"], lang)

    return trip


def translate_custom_paragraphs(db: Session, paragraphs: list, lang: str | None) -> list:
    """Trip wizard "custom paragraphs": title, plain content and rich HTML."""
    if not lang or not isinstance(paragraphs, list):
        return paragraphs
    from .rich_text import translate_html
    out = []
    for p in paragraphs:
        if not isinstance(p, dict):
            continue
        q = dict(p)
        q["title"] = translate_text(db, p.get("title"), lang) if p.get("title") else p.get("title")
        q["content"] = translate_text(db, p.get("content"), lang) if p.get("content") else p.get("content")
        if p.get("contentHtml"):
            q["contentHtml"] = translate_html(db, p["contentHtml"], lang)
        out.append(q)
    return out

def translate_news_article(db: Session, article: dict, lang: str | None) -> dict:
    if not lang:
        return article
    article["title"] = translate_text(db, article.get("title"), lang)
    article["body"] = translate_text(db, article.get("body"), lang)
    return article

def translate_blog_post(db: Session, post: dict, lang: str | None) -> dict:
    if not lang:
        return post
    post["title"] = translate_text(db, post.get("title"), lang)
    return post

def translate_tour_package(db: Session, package: dict, lang: str | None) -> dict:
    if not lang:
        return package
    package["title"] = translate_text(db, package.get("title"), lang)
    package["body"] = translate_text(db, package.get("body"), lang)
    return package

def translate_review(db: Session, review: dict, lang: str | None) -> dict:
    if not lang:
        return review
    review["context"] = translate_text(db, review.get("context"), lang)
    review["body"] = translate_text(db, review.get("body"), lang)
    return review

def translate_supplier(db: Session, supplier: dict, lang: str | None) -> dict:
    if not lang:
        return supplier
    supplier["type"] = translate_text(db, supplier.get("type"), lang)
    if supplier.get("country"):
        supplier["country"] = translate_text(db, supplier.get("country"), lang)
    return supplier

def translate_supplier_service(db: Session, service: dict, lang: str | None) -> dict:
    if not lang:
        return service
    service["name"] = translate_text(db, service.get("name"), lang)
    if service.get("description"):
        service["description"] = translate_text(db, service.get("description"), lang)
    return service

def translate_contact(db: Session, contact: dict, lang: str | None) -> dict:
    if not lang:
        return contact
    if contact.get("status"):
        contact["status"] = translate_text(db, contact.get("status"), lang)
    if contact.get("source"):
        contact["source"] = translate_text(db, contact.get("source"), lang)
    return contact

def translate_note(db: Session, note: dict, lang: str | None) -> dict:
    if not lang:
        return note
    if note.get("body"):
        note["body"] = translate_text(db, note.get("body"), lang)
    return note

def translate_opportunity(db: Session, opp: dict, lang: str | None) -> dict:
    if not lang:
        return opp
    if opp.get("title"):
        opp["title"] = translate_text(db, opp.get("title"), lang)
    if opp.get("source"):
        opp["source"] = translate_text(db, opp.get("source"), lang)
    if opp.get("stage") and isinstance(opp["stage"], dict):
        if opp["stage"].get("name"):
            opp["stage"]["name"] = translate_text(db, opp["stage"]["name"], lang)
    if opp.get("trips") and isinstance(opp["trips"], list):
        for t in opp["trips"]:
            if t.get("title"):
                t["title"] = translate_text(db, t.get("title"), lang)
            if t.get("destination"):
                t["destination"] = translate_text(db, t.get("destination"), lang)
    return opp

def translate_inquiry(db: Session, inquiry: dict, lang: str | None) -> dict:
    if not lang:
        return inquiry
    if inquiry.get("city"):
        inquiry["city"] = translate_text(db, inquiry.get("city"), lang)
    if inquiry.get("packageType"):
        inquiry["packageType"] = translate_text(db, inquiry.get("packageType"), lang)
    if inquiry.get("interests"):
        inquiry["interests"] = translate_text(db, inquiry.get("interests"), lang)
    if inquiry.get("message"):
        inquiry["message"] = translate_text(db, inquiry.get("message"), lang)
    return inquiry

def translate_calendar_event(db: Session, event: dict, lang: str | None) -> dict:
    if not lang:
        return event
    # If the calendar event has a nested trip object, translate its destination
    if event.get("trip") and isinstance(event["trip"], dict):
        if event["trip"].get("destination"):
            event["trip"]["destination"] = translate_text(db, event["trip"]["destination"], lang)
        if event["trip"].get("title"):
            event["trip"]["title"] = translate_text(db, event["trip"]["title"], lang)
    return event

def translate_itinerary_doc(db: Session, doc: dict, lang: str | None) -> dict:
    if not lang:
        return doc
    if doc.get("name"):
        doc["name"] = translate_text(db, doc.get("name"), lang)
    if doc.get("description"):
        doc["description"] = translate_text(db, doc.get("description"), lang)
    if doc.get("category"):
        doc["category"] = translate_text(db, doc.get("category"), lang)
    return doc

def translate_library_block(db: Session, block: dict, lang: str | None) -> dict:
    if not lang:
        return block
    if block.get("name"):
        block["name"] = translate_text(db, block.get("name"), lang)
    if block.get("block_type"):
        block["block_type"] = translate_text(db, block.get("block_type"), lang)
    if block.get("content"):
        block["content"] = translate_text(db, block.get("content"), lang)
    return block


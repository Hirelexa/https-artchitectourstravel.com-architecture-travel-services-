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

def translate_text_via_api(text: str, target_lang_code: str) -> str:
    if not text.strip():
        return text
    try:
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        
        url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl={target_lang_code}&dt=t&q={urllib.parse.quote(text)}"
        response = requests.get(url, timeout=5, verify=False)
        if response.status_code == 200:
            res_json = response.json()
            translated = "".join([part[0] for part in res_json[0] if part and part[0]])
            return translated
    except Exception as e:
        logger.error(f"Google Translate API call failed: {e}")
    return text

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

    return trip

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


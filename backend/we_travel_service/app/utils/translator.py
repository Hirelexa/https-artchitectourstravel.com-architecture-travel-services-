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


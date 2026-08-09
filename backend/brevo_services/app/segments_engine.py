"""Predefined segment definitions + the custom-segment criteria evaluator."""
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from sqlalchemy import func as sa_func, or_
from sqlalchemy.orm import Session

from . import models

ENGAGEMENT_WINDOW_DAYS = 30


def _cutoff(days: int = ENGAGEMENT_WINDOW_DAYS) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


# ════════════════════════════════════════
#  PREDEFINED SEGMENTS
# ════════════════════════════════════════
PREDEFINED_SEGMENTS = [
    {
        "key": "portuguese_language",
        "name": "Portuguese Speakers",
        "category": models.SegmentCategory.DEMOGRAPHICS,
        "description": "Contacts whose preferred language is Portuguese (PT).",
    },
    {
        "key": "french_language",
        "name": "French Speakers",
        "category": models.SegmentCategory.DEMOGRAPHICS,
        "description": "Contacts whose preferred language is French (FR).",
    },
    {
        "key": "english_language",
        "name": "English Speakers",
        "category": models.SegmentCategory.DEMOGRAPHICS,
        "description": "Contacts whose preferred language is English (EN).",
    },
    {
        "key": "spanish_language",
        "name": "Spanish Speakers",
        "category": models.SegmentCategory.DEMOGRAPHICS,
        "description": "Contacts whose preferred language is Spanish (ES).",
    },
    {
        "key": "catalan_language",
        "name": "Catalan Speakers",
        "category": models.SegmentCategory.DEMOGRAPHICS,
        "description": "Contacts whose preferred language is Catalan (CA).",
    },
]


def resolve_language_portuguese(db: Session):
    contacts = db.query(models.Contact).all()
    matched_ids = []
    for c in contacts:
        val = str((c.attributes or {}).get("idioma") or "").lower()
        if "portuguese" in val or "pt" in val or val == "pt":
            matched_ids.append(c.id)
    if not matched_ids:
        return db.query(models.Contact).filter(False)
    return db.query(models.Contact).filter(models.Contact.id.in_(matched_ids))


def resolve_language_french(db: Session):
    contacts = db.query(models.Contact).all()
    matched_ids = []
    for c in contacts:
        val = str((c.attributes or {}).get("idioma") or "").lower()
        if "french" in val or "fr" in val or val == "fr":
            matched_ids.append(c.id)
    if not matched_ids:
        return db.query(models.Contact).filter(False)
    return db.query(models.Contact).filter(models.Contact.id.in_(matched_ids))


def resolve_language_english(db: Session):
    contacts = db.query(models.Contact).all()
    matched_ids = []
    for c in contacts:
        val = str((c.attributes or {}).get("idioma") or "").lower()
        if "english" in val or "en" in val or val == "en":
            matched_ids.append(c.id)
    if not matched_ids:
        return db.query(models.Contact).filter(False)
    return db.query(models.Contact).filter(models.Contact.id.in_(matched_ids))


def resolve_language_spanish(db: Session):
    contacts = db.query(models.Contact).all()
    matched_ids = []
    for c in contacts:
        val = str((c.attributes or {}).get("idioma") or "").lower()
        if "spanish" in val or "es" in val or val == "es":
            matched_ids.append(c.id)
    if not matched_ids:
        return db.query(models.Contact).filter(False)
    return db.query(models.Contact).filter(models.Contact.id.in_(matched_ids))


def resolve_language_catalan(db: Session):
    contacts = db.query(models.Contact).all()
    matched_ids = []
    for c in contacts:
        val = str((c.attributes or {}).get("idioma") or "").lower()
        if "catalan" in val or "ca" in val or val == "ca":
            matched_ids.append(c.id)
    if not matched_ids:
        return db.query(models.Contact).filter(False)
    return db.query(models.Contact).filter(models.Contact.id.in_(matched_ids))


PREDEFINED_RESOLVERS = {
    "portuguese_language": resolve_language_portuguese,
    "french_language": resolve_language_french,
    "english_language": resolve_language_english,
    "spanish_language": resolve_language_spanish,
    "catalan_language": resolve_language_catalan,
}


def resolve_predefined_segment(db: Session, key: str, campaign_id: Optional[str] = None):
    resolver = PREDEFINED_RESOLVERS.get(key)
    if not resolver:
        return None
    if key == "unsubscribed_after_campaign":
        return resolver(db, campaign_id=campaign_id)
    return resolver(db)


# ════════════════════════════════════════
#  CUSTOM SEGMENT CRITERIA EVALUATOR
#  Only four condition fields are allowed (product rule — see schemas.py
#  ALLOWED_SEGMENT_FIELDS, validated on write; re-checked here on read so a
#  segment written before this rule existed can't silently match on a
#  since-disallowed field):
#      {"field": "status", "operator": "equals", "value": "subscribed"},
#      {"field": "attribute:bd_newsletter", "operator": "equals", "value": "..."},
#      {"field": "attribute:idioma", "operator": "equals", "value": "..."},
#      {"field": "attribute:tipo_de_cliente", "operator": "equals", "value": "..."},
# ════════════════════════════════════════
ALLOWED_SEGMENT_FIELDS = {"status", "attribute:bd_newsletter", "attribute:idioma", "attribute:tipo_de_cliente"}


def _condition_matches(contact: models.Contact, condition: dict) -> bool:
    field = condition.get("field", "")
    operator = condition.get("operator", "equals")
    value = condition.get("value")

    if field not in ALLOWED_SEGMENT_FIELDS:
        return False

    if field == "status":
        actual = contact.status.value if hasattr(contact.status, "value") else contact.status
        return actual == value

    if field.startswith("attribute:"):
        attr_name = field.split(":", 1)[1]
        actual = (contact.attributes or {}).get(attr_name)
        if operator == "contains":
            return str(value or "").lower() in str(actual or "").lower()
        if operator == "not_empty":
            return bool(actual)
        return str(actual or "").strip().lower() == str(value or "").strip().lower()

    return False


def resolve_custom_segment_contacts(db: Session, segment: models.Segment) -> List[models.Contact]:
    criteria = segment.criteria or {}
    conditions = criteria.get("conditions") or []
    match = criteria.get("match", "all")

    if not conditions:
        return []

    candidates = db.query(models.Contact).all()
    matched = []
    for contact in candidates:
        results = [_condition_matches(contact, c) for c in conditions]
        ok = all(results) if match == "all" else any(results)
        if ok:
            matched.append(contact)
    return matched


def get_segment_contacts(db: Session, segment_id: str) -> List[models.Contact]:
    # Check custom segment first
    segment = db.query(models.Segment).filter(models.Segment.id == segment_id).first()
    if segment:
        return resolve_custom_segment_contacts(db, segment)
    # Check predefined segment
    q = resolve_predefined_segment(db, segment_id)
    if q:
        return q.all()
    return []

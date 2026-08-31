"""Predefined segment definitions + the dynamic, SQL-pushdown custom-segment
query builder (plan §4 / Step 4).

Replaces the old hardcoded 4-field allowlist and Python full-table-scan
matcher (`db.query(Contact).all()` then filter in a loop) with real
SQLAlchemy filter expressions evaluated by Postgres — segments no longer
load every contact into memory to evaluate a condition, and the definition
in `Segment.criteria` stays the single source of truth (nothing is
materialized into a separate table).
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, cast, func as sa_func, or_, String
from sqlalchemy.orm import Query, Session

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


def _language_filter(code: str, word: str):
    """Real-column-first, JSON-attribute-fallback SQL match. Deliberately
    stricter than the old version: the 2-letter code only matches exactly
    (not as a substring), so e.g. "pt" no longer matches "sept" — only the
    full word ("portuguese") is matched as a substring."""
    lang_col = models.Contact.language
    attr_val = models.Contact.attributes.op("->>")("idioma")
    return or_(
        sa_func.lower(lang_col) == code,
        sa_func.lower(lang_col).ilike(f"%{word}%"),
        sa_func.lower(attr_val) == code,
        sa_func.lower(attr_val).ilike(f"%{word}%"),
    )


def resolve_language_portuguese(db: Session):
    return db.query(models.Contact).filter(_language_filter("pt", "portuguese"))


def resolve_language_french(db: Session):
    return db.query(models.Contact).filter(_language_filter("fr", "french"))


def resolve_language_english(db: Session):
    return db.query(models.Contact).filter(_language_filter("en", "english"))


def resolve_language_spanish(db: Session):
    return db.query(models.Contact).filter(_language_filter("es", "spanish"))


def resolve_language_catalan(db: Session):
    return db.query(models.Contact).filter(_language_filter("ca", "catalan"))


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
    return resolver(db)


# ════════════════════════════════════════
#  CUSTOM SEGMENTS — dynamic rule-based query builder
#
#  A segment's `criteria` is a tree:
#    {"match": "all"|"any",
#     "conditions": [{"field": "...", "operator": "...", "value": ...}, ...],
#     "groups": [<nested criteria tree>, ...]}
#  `groups` is what gives nested AND/OR — each group is itself a full
#  criteria tree, combined into the parent with the parent's own `match`.
# ════════════════════════════════════════

# Real Contact columns a segment may filter on, grouped by comparison "kind"
# (controls which operators are valid). Anything not listed here is only
# reachable via the `attribute:<name>` prefix, which covers every
# admin-defined ContactAttribute plus arbitrary keys already present in the
# `attributes` JSON blob (e.g. legacy `idioma`/`tipo_de_cliente`/`bd_newsletter`).
_STRING_FIELDS = {
    "email": models.Contact.email,
    "first_name": models.Contact.first_name,
    "last_name": models.Contact.last_name,
    "phone": models.Contact.phone,
    "country": models.Contact.country,
    "language": models.Contact.language,
    "status": models.Contact.status,
    "we_travel_contact_id": models.Contact.we_travel_contact_id,
}
_BOOLEAN_FIELDS = {
    "marketing_opt_in": models.Contact.marketing_opt_in,
}
_DATETIME_FIELDS = {
    "created_at": models.Contact.created_at,
    "updated_at": models.Contact.updated_at,
    "consent_at": models.Contact.consent_at,
    "unsubscribed_at": models.Contact.unsubscribed_at,
}

STRING_OPERATORS = {
    "equals", "not_equals", "not equals", "contains", "does_not_contain", "not_contains",
    "starts_with", "ends_with", "is_empty", "not_empty", "is_not_empty", "greater_than", "less_than"
}
BOOLEAN_OPERATORS = {"equals", "not_equals", "not equals"}
DATETIME_OPERATORS = {"greater_than", "less_than", "equals", "not_equals", "is_empty", "not_empty", "is_not_empty"}
TAGS_OPERATORS = {"contains", "does_not_contain", "not_contains", "not_empty", "is_empty", "is_not_empty"}


def _normalize_operator(op: str) -> str:
    if not op:
        return "equals"
    o = op.lower().strip().replace(" ", "_")
    if o == "not_equals":
        return "not_equals"
    if o in ("does_not_contain", "not_contains"):
        return "does_not_contain"
    if o in ("is_not_empty", "not_empty"):
        return "not_empty"
    return o


def allowed_segment_fields() -> List[str]:
    """Every field name a segment condition may reference — exposed so the
    admin API/UI can introspect it instead of hardcoding a duplicate list."""
    return sorted(set(_STRING_FIELDS) | set(_BOOLEAN_FIELDS) | set(_DATETIME_FIELDS)) + ["attribute:<name>", "tags"]


def _field_kind(field: str) -> str:
    if field == "tags":
        return "tags"
    if field in _STRING_FIELDS or field.startswith("attribute:") or field.startswith("attr:"):
        return "string"
    if field in _BOOLEAN_FIELDS:
        return "boolean"
    if field in _DATETIME_FIELDS:
        return "datetime"
    # Default fallback for arbitrary custom fields
    return "string"


def validate_field_operator(field: Optional[str], operator: Optional[str]) -> None:
    if not field:
        raise ValueError("Segment condition is missing a 'field'")
    kind = _field_kind(field)
    norm_op = _normalize_operator(operator)
    allowed = {
        "string": STRING_OPERATORS, "boolean": BOOLEAN_OPERATORS,
        "datetime": DATETIME_OPERATORS, "tags": TAGS_OPERATORS,
    }[kind]
    if norm_op not in allowed:
        raise ValueError(
            f"Operator '{operator}' is not valid for field '{field}' — allowed: {sorted(allowed)}"
        )


def _coerce_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    try:
        text = str(value)
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def _condition_to_clause(condition: Dict[str, Any]):
    """Translate one {"field","operator","value"} condition into a real
    SQLAlchemy filter expression."""
    field = condition.get("field") or condition.get("attribute") or "email"
    operator = _normalize_operator(condition.get("operator") or "equals")
    value = condition.get("value")
    kind = _field_kind(field)

    if kind == "tags":
        tags_text = cast(models.Contact.tags, String)
        if operator == "is_empty":
            return or_(models.Contact.tags.is_(None), tags_text == "[]")
        if operator == "not_empty":
            return and_(models.Contact.tags.isnot(None), tags_text != "[]")
        tag_value = str(value or "")
        if operator == "does_not_contain":
            return ~tags_text.ilike(f'%"{tag_value}"%')
        return tags_text.ilike(f'%"{tag_value}"%')

    if kind == "string":
        if field.startswith("attribute:") or field.startswith("attr:"):
            attr_name = field.split(":", 1)[1]
            column = models.Contact.attributes.op("->>")(attr_name)
        elif field in _STRING_FIELDS:
            column = _STRING_FIELDS[field]
            if field == "status":
                value = value.value if hasattr(value, "value") else value
        else:
            column = models.Contact.attributes.op("->>")(field)

        if operator == "is_empty":
            return or_(column.is_(None), cast(column, String) == "")
        if operator == "not_empty":
            return and_(column.isnot(None), cast(column, String) != "")

        text_value = "" if value is None else str(value)
        col_text = cast(column, String)
        if operator == "equals":
            return sa_func.lower(col_text) == text_value.lower()
        if operator == "not_equals":
            return sa_func.lower(col_text) != text_value.lower()
        if operator == "contains":
            return col_text.ilike(f"%{text_value}%")
        if operator == "does_not_contain":
            return ~col_text.ilike(f"%{text_value}%")
        if operator == "starts_with":
            return col_text.ilike(f"{text_value}%")
        if operator == "ends_with":
            return col_text.ilike(f"%{text_value}")
        if operator == "greater_than":
            return col_text > text_value
        if operator == "less_than":
            return col_text < text_value

    if kind == "boolean":
        column = _BOOLEAN_FIELDS.get(field, models.Contact.marketing_opt_in)
        bool_value = value in (True, "true", "True", "1", 1)
        return column == bool_value if operator == "equals" else column != bool_value

    if kind == "datetime":
        column = _DATETIME_FIELDS.get(field, models.Contact.created_at)
        if operator == "is_empty":
            return column.is_(None)
        if operator == "not_empty":
            return column.isnot(None)
        dt_value = _coerce_datetime(value)
        if dt_value is None:
            return column.isnot(None) if operator == "not_empty" else column.is_(None)
        if operator == "greater_than":
            return column > dt_value
        if operator == "less_than":
            return column < dt_value
        if operator == "equals":
            return column == dt_value

    return sa_func.lower(cast(models.Contact.email, String)) == str(value or "").lower()


def _criteria_to_clause(criteria: Dict[str, Any]):
    """Recursively translate a {"match","conditions","groups"} tree into one
    SQLAlchemy boolean expression."""
    match = (criteria.get("match") or criteria.get("logic") or "all").lower()
    combinator = and_ if match in ("all", "and") else or_

    clauses = []
    for c in (criteria.get("conditions") or criteria.get("rules") or []):
        if "field" in c or "attribute" in c:
            clauses.append(_condition_to_clause(c))
        elif "conditions" in c or "groups" in c or "rules" in c:
            sub = _criteria_to_clause(c)
            if sub is not None:
                clauses.append(sub)

    for group in criteria.get("groups") or []:
        group_clause = _criteria_to_clause(group)
        if group_clause is not None:
            clauses.append(group_clause)

    if not clauses:
        return None
    return combinator(*clauses)


def build_segment_query(db: Session, criteria: Dict[str, Any]) -> Optional[Query]:
    clause = _criteria_to_clause(criteria or {})
    if clause is None:
        return None
    return db.query(models.Contact).filter(clause)


def resolve_custom_segment_contacts(db: Session, segment: models.Segment) -> List[models.Contact]:
    q = build_segment_query(db, segment.criteria or {})
    return q.all() if q is not None else []


def count_custom_segment_contacts(db: Session, segment: models.Segment) -> int:
    q = build_segment_query(db, segment.criteria or {})
    return q.count() if q is not None else 0


def evaluate_condition(db: Session, contact_id: str, condition: Dict[str, Any]) -> bool:
    """Evaluates one condition or condition tree against a contact."""
    if not condition:
        return True
    if any(k in condition for k in ("match", "logic", "groups", "conditions", "rules")):
        clause = _criteria_to_clause(condition)
    else:
        clause = _condition_to_clause(condition)
    if clause is None:
        return True
    return db.query(models.Contact.id).filter(models.Contact.id == contact_id, clause).first() is not None


def get_segment_contacts(db: Session, segment_id: str) -> List[models.Contact]:
    # Check custom segment first
    segment = db.query(models.Segment).filter(models.Segment.id == segment_id).first()
    if segment:
        return resolve_custom_segment_contacts(db, segment)
    # Check predefined segment
    q = resolve_predefined_segment(db, segment_id)
    if q is not None:
        return q.all()
    return []

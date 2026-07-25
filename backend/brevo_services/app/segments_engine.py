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
        "key": "engaged_email_contacts",
        "name": "Engaged email contacts",
        "category": models.SegmentCategory.EMAIL_MARKETING,
        "description": (
            "Contacts who have opened or clicked an email campaign in the last 30 days "
            "(sent through Campaigns or Automations)."
        ),
    },
    {
        "key": "unengaged_email_contacts",
        "name": "Unengaged email contacts",
        "category": models.SegmentCategory.EMAIL_MARKETING,
        "description": "Contacts who have not opened or clicked an email campaign in the last 30 days.",
    },
    {
        "key": "all_email_subscribers",
        "name": "All email subscribers",
        "category": models.SegmentCategory.EMAIL_MARKETING,
        "description": "Contacts that are subscribed to your email campaigns.",
    },
    {
        "key": "new_email_contacts",
        "name": "New email contacts",
        "category": models.SegmentCategory.EMAIL_MARKETING,
        "description": "Email contacts who have signed up in the past 30 days.",
    },
    {
        "key": "frequently_contacted",
        "name": "Frequently contacted by email",
        "category": models.SegmentCategory.EMAIL_MARKETING,
        "description": "Contacts who have received 10 or more email campaigns in the past 30 days.",
    },
    {
        "key": "unsubscribed_after_campaign",
        "name": "Unsubscribed after a specific email campaign",
        "category": models.SegmentCategory.EMAIL_MARKETING,
        "description": "Email contacts who have unsubscribed after receiving a specific email campaign.",
    },
]


def _engaged_contact_ids_query(db: Session, cutoff: datetime):
    return (
        db.query(models.CampaignSend.contact_id)
        .filter(
            models.CampaignSend.sent_at >= cutoff,
            or_(models.CampaignSend.opened_at.isnot(None), models.CampaignSend.clicked_at.isnot(None)),
        )
        .distinct()
    )


def contacts_engaged_email(db: Session):
    cutoff = _cutoff()
    ids = [row[0] for row in _engaged_contact_ids_query(db, cutoff).all()]
    if not ids:
        return db.query(models.Contact).filter(False)
    return db.query(models.Contact).filter(models.Contact.id.in_(ids))


def contacts_unengaged_email(db: Session):
    cutoff = _cutoff()
    engaged_ids = _engaged_contact_ids_query(db, cutoff)
    return (
        db.query(models.Contact)
        .filter(models.Contact.status == models.ContactStatus.SUBSCRIBED)
        .filter(~models.Contact.id.in_(engaged_ids))
    )


def contacts_all_email_subscribers(db: Session):
    return db.query(models.Contact).filter(models.Contact.status == models.ContactStatus.SUBSCRIBED)


def contacts_new_email(db: Session):
    return db.query(models.Contact).filter(models.Contact.created_at >= _cutoff())


def contacts_frequently_contacted(db: Session):
    cutoff = _cutoff()
    frequent_ids_sub = (
        db.query(models.CampaignSend.contact_id)
        .filter(models.CampaignSend.sent_at >= cutoff)
        .group_by(models.CampaignSend.contact_id)
        .having(sa_func.count(models.CampaignSend.id) >= 10)
    )
    ids = [row[0] for row in frequent_ids_sub.all()]
    if not ids:
        return db.query(models.Contact).filter(False)
    return db.query(models.Contact).filter(models.Contact.id.in_(ids))


def contacts_unsubscribed_after_campaign(db: Session, campaign_id: Optional[str] = None):
    q = db.query(models.Contact).filter(models.Contact.unsubscribed_via_campaign_id.isnot(None))
    if campaign_id:
        q = q.filter(models.Contact.unsubscribed_via_campaign_id == campaign_id)
    return q


PREDEFINED_RESOLVERS = {
    "engaged_email_contacts": contacts_engaged_email,
    "unengaged_email_contacts": contacts_unengaged_email,
    "all_email_subscribers": contacts_all_email_subscribers,
    "new_email_contacts": contacts_new_email,
    "frequently_contacted": contacts_frequently_contacted,
    "unsubscribed_after_campaign": contacts_unsubscribed_after_campaign,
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
#  criteria = {"match": "all"|"any", "conditions": [
#      {"field": "status", "operator": "equals", "value": "subscribed"},
#      {"field": "email", "operator": "contains", "value": "@gmail.com"},
#      {"field": "created_at", "operator": "within_days", "value": 30},
#      {"field": "attribute:city", "operator": "equals", "value": "Chicago"},
#  ]}
# ════════════════════════════════════════
def _condition_matches(contact: models.Contact, condition: dict) -> bool:
    field = condition.get("field", "")
    operator = condition.get("operator", "equals")
    value = condition.get("value")

    if field == "status":
        actual = contact.status.value if hasattr(contact.status, "value") else contact.status
        return actual == value

    if field == "email":
        email = (contact.email or "").lower()
        target = str(value or "").lower()
        return target in email if operator == "contains" else email == target

    if field == "created_at":
        if operator == "within_days" and contact.created_at:
            days = int(value or 0)
            return contact.created_at >= _cutoff(days)
        return False

    if field.startswith("attribute:"):
        attr_name = field.split(":", 1)[1]
        actual = (contact.attributes or {}).get(attr_name)
        if operator == "contains":
            return str(value or "").lower() in str(actual or "").lower()
        if operator == "not_empty":
            return bool(actual)
        return actual == value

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

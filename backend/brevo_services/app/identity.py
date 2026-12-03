"""Single entry point for resolving/creating a contact from anywhere else in
the codebase (plan §7 — Contact / CRM Relationship).

Replaces the raw-SQL upsert blocks that used to be duplicated across
trip-service's inquiry + newsletter endpoints and we_travel_service's
booking-creation path. Those three call sites now all call
`resolve_or_create_contact()` instead of hand-rolling their own upsert SQL.

Ownership stays split exactly as decided in the plan:
  - we_travel.contacts stays the CRM/lifecycle source of truth (LEAD/CUSTOMER).
    It's owned by we_travel_service, so this module only ever touches it via
    parameterized raw SQL (the same cross-schema-access pattern already used
    everywhere else in this codebase — no service imports another service's
    ORM models directly).
  - brevo.contacts stays the marketing source of truth (subscription status,
    consent, lists, segments). It's owned by brevo_services, so this module
    uses the real ORM model for it.
  - The two are linked by `brevo.contacts.we_travel_contact_id`, populated
    here and never re-derived from an email match once set — email is only
    used to *find* a contact, not as the ongoing relationship key.

Business rules enforced here (do not weaken without re-reading the spec):
  - An inquiry/newsletter/booking submission does NOT imply marketing
    consent. `marketing_opt_in` is only set True when a caller explicitly
    passes it (e.g. the newsletter checkbox was actually checked) — never
    inferred from "they filled out a form".
  - Consent, once granted, is never silently revoked by this function — only
    an explicit unsubscribe action may do that (Phase 22). A later
    submission that doesn't request marketing consent leaves an already
    opted-in contact's consent untouched.
  - `we_travel.contacts.status` is never downgraded from CUSTOMER back to
    LEAD by this function.
"""
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Dict, Optional
import logging
import re
import uuid

from sqlalchemy import func, text
from sqlalchemy.orm import Session

from . import models

logger = logging.getLogger(__name__)


@dataclass
class ResolvedIdentity:
    contact: models.Contact          # brevo.contacts row (marketing identity)
    we_travel_contact_id: str        # we_travel.contacts row id (CRM identity)
    we_travel_contact_created: bool
    brevo_contact_created: bool


def _upsert_we_travel_contact(
    db: Session,
    email: str,
    first_name: Optional[str],
    last_name: Optional[str],
    phone: Optional[str],
    source: Optional[str],
) -> tuple[str, bool]:
    """Upsert we_travel.contacts by email. Never downgrades an existing
    CUSTOMER back to LEAD. Returns (contact_id, created)."""
    # Unique 02/12: matched like uq_we_travel_contacts_email_ci
    # (lower(btrim(email))) so a contact imported as "Ana@X.com" is found for
    # "ana@x.com" instead of getting a duplicate; oldest row first.
    existing = db.execute(
        text(
            "SELECT id, status FROM we_travel.contacts WHERE lower(btrim(email)) = :email "
            "ORDER BY (email = :email) DESC, created_at ASC NULLS LAST LIMIT 1"
        ),
        {"email": email},
    ).fetchone()

    if existing:
        contact_id, current_status = existing[0], existing[1]
        if current_status != "CUSTOMER":
            db.execute(
                text(
                    "UPDATE we_travel.contacts "
                    "SET status = 'LEAD', first_name = COALESCE(:first_name, first_name), "
                    "last_name = COALESCE(:last_name, last_name), phone = COALESCE(:phone, phone) "
                    "WHERE id = :id"
                ),
                {"id": contact_id, "first_name": first_name, "last_name": last_name, "phone": phone},
            )
        return contact_id, False

    contact_id = str(uuid.uuid4())
    db.execute(
        text(
            "INSERT INTO we_travel.contacts (id, first_name, last_name, email, phone, status, source) "
            "VALUES (:id, :first_name, :last_name, :email, :phone, 'LEAD', :source)"
        ),
        {
            "id": contact_id,
            "first_name": first_name,
            "last_name": last_name,
            "email": email,
            "phone": phone,
            "source": source,
        },
    )
    return contact_id, True


def resolve_or_create_contact(
    db: Session,
    email: str,
    *,
    first_name: Optional[str] = None,
    last_name: Optional[str] = None,
    phone: Optional[str] = None,
    language: Optional[str] = None,
    country: Optional[str] = None,
    source: Optional[str] = None,
    attributes: Optional[dict] = None,
    marketing_opt_in: Optional[bool] = None,
    consent_source: Optional[str] = None,
    sync_we_travel: bool = True,
) -> ResolvedIdentity:
    """Resolve-or-create a contact's identity across both the CRM
    (we_travel.contacts) and marketing (brevo.contacts) stores.

    Does not commit — callers control the transaction boundary, exactly as
    the code this replaces did (the caller commits once, after this and
    whatever else it needs to do in the same request, succeeds).
    """
    email = (email or "").strip().lower()
    if not email:
        raise ValueError("resolve_or_create_contact requires a non-empty email")

    we_travel_contact_id: Optional[str] = None
    we_travel_created = False
    if sync_we_travel:
        we_travel_contact_id, we_travel_created = _upsert_we_travel_contact(
            db, email, first_name, last_name, phone, source or "Website"
        )

    # Unique 02/12: case-insensitive like uq_brevo_contacts_email_ci; an
    # exact (already lower-case) match wins over an older mixed-case row.
    contact = db.query(models.Contact).filter(models.Contact.email == email).first()
    if contact is None:
        contact = (
            db.query(models.Contact)
            .filter(func.lower(func.trim(models.Contact.email)) == email)
            .order_by(models.Contact.created_at.asc())
            .first()
        )
    brevo_created = contact is None

    merged_attributes = dict(contact.attributes or {}) if contact else {}
    if attributes:
        merged_attributes.update(attributes)
    if language:
        # Keep the legacy attribute key in sync for existing UI/segment code
        # that still reads attributes["idioma"] until it's migrated to the
        # real `language` column.
        merged_attributes.setdefault("idioma", language)

    now = datetime.now(timezone.utc)
    granting_consent = marketing_opt_in is True
    newly_subscribed = False   # this call is the one that actually granted consent
    is_resubscribe = False     # ...and they had unsubscribed at some point before

    if contact is None:
        contact = models.Contact(
            email=email,
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            language=language,
            country=country,
            we_travel_contact_id=we_travel_contact_id,
            attributes=merged_attributes,
            status=models.ContactStatus.SUBSCRIBED if granting_consent else models.ContactStatus.UNSUBSCRIBED,
            marketing_opt_in=granting_consent,
            consent_at=now if granting_consent else None,
            consent_source=consent_source if granting_consent else None,
        )
        db.add(contact)
        newly_subscribed = granting_consent
    else:
        if first_name:
            contact.first_name = first_name
        if last_name:
            contact.last_name = last_name
        if phone:
            contact.phone = phone
        if language:
            contact.language = language
        if country:
            contact.country = country
        contact.attributes = merged_attributes
        if we_travel_contact_id and not contact.we_travel_contact_id:
            contact.we_travel_contact_id = we_travel_contact_id
        if granting_consent and not contact.marketing_opt_in:
            is_resubscribe = contact.unsubscribed_at is not None
            contact.marketing_opt_in = True
            contact.consent_at = now
            contact.consent_source = consent_source
            contact.status = models.ContactStatus.SUBSCRIBED
            contact.unsubscribed_at = None
            newly_subscribed = True
        # NOTE: marketing_opt_in is never set to False here — only an explicit
        # unsubscribe action (Phase 22) may revoke consent.

    db.flush()  # assigns contact.id without committing the caller's transaction

    if newly_subscribed:
        db.add(models.ContactActivity(
            contact_id=contact.id,
            event_type="resubscribed" if is_resubscribe else "subscribed",
            detail={"source": consent_source},
        ))
        db.flush()

    return ResolvedIdentity(
        contact=contact,
        we_travel_contact_id=we_travel_contact_id or contact.we_travel_contact_id,
        we_travel_contact_created=we_travel_created,
        brevo_contact_created=brevo_created,
    )


# ───────────────────────────────────────────── form data → contact
# Client feedback 26/11 (B5/B7): every public form (inquiries, newsletter,
# passport, bookings, Brevo-style forms) saves ALL its data on the contact,
# merged, never wiping what is already there. Dictionary fields go through
# contact_fields.apply_contact_fields(); keys that are not in the dictionary
# yet are kept in contact.attributes (and logged) instead of being dropped.

# Inquiry data that has no standard field in the Phase 0 dictionary.
# Registered once (idempotently) so they show up in Contacts -> Columns and in
# the form builder's "Database field" list. key, label, type, group.
FORM_EXTRA_FIELDS = [
    ("inquiry_type", "Last inquiry type", "text", "preferences"),
    ("package_type", "Package type", "text", "preferences"),
    ("duration", "Trip duration", "text", "preferences"),
    ("last_inquiry_message", "Last inquiry message", "text", "preferences"),
    ("last_inquiry_at", "Last inquiry date", "date", "preferences"),
]

# Keys that must never be written into attributes from a public form: real
# contact columns (status, tags, consent...) are added at runtime, plus form
# plumbing.
_NEVER_STORE = {
    "message", "recaptcha_token", "privacy_consent", "consent", "password",
    "form_type", "auth_token", "payment_token",
}
_MAX_UNKNOWN_FIELDS = 30
_MAX_TEXT = 2000
_ATTRIBUTE_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


def ensure_form_extra_fields(db: Session, dictionary: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Register FORM_EXTRA_FIELDS in brevo.contact_attributes when missing.
    Runs inside a savepoint so a concurrent insert never breaks the caller's
    transaction. Returns the (re)loaded dictionary {key: ContactAttribute}."""
    from .contact_fields import load_dictionary

    fields = dictionary if dictionary is not None else load_dictionary(db)
    missing = [row for row in FORM_EXTRA_FIELDS if row[0] not in fields]
    if not missing:
        return fields
    try:
        with db.begin_nested():
            top = db.query(func.max(models.ContactAttribute.sort_order)).scalar() or 0
            for index, (key, label, ftype, group) in enumerate(missing):
                db.add(models.ContactAttribute(
                    name=key,
                    type=models.ContactAttributeType(ftype),
                    label=label,
                    field_group=group,
                    options=[],
                    is_system=True,  # written by the backend: cannot be deleted
                    sort_order=top + (index + 1) * 10,
                    created_by="system",
                ))
    except Exception as exc:  # noqa: BLE001 - e.g. another request inserted it first
        logger.warning("Contact form fields not registered: %s", exc)
    return load_dictionary(db)


def _clean_unknown_value(value: Any) -> Any:
    if isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, (list, tuple, set)):
        items = [str(v).strip()[:500] for v in value if v is not None and str(v).strip()]
        return items[:50] or None
    if isinstance(value, dict):
        return None
    text_value = str(value).strip()
    return text_value[:_MAX_TEXT] or None


def save_form_data(
    db: Session,
    contact: models.Contact,
    data: Dict[str, Any],
    *,
    source: Optional[str] = None,
    keep_unknown: bool = True,
    context: Optional[str] = None,
) -> Dict[str, Any]:
    """Write form data (form keys -> values) onto a brevo.contacts row.

    * Keys known to the field dictionary go through apply_contact_fields()
      (columns / attributes, blanks ignored, multi values merged, consent only
      ever granted, ``source`` kept as the first-touch origin).
    * With keep_unknown, other keys are stored as attributes[snake_case_key]
      (never contact columns, never removed, blanks ignored) and logged, so a
      field an admin added to a form is not lost before it is added to the
      dictionary.

    Returns the keys apply_contact_fields() did not know. Does not commit.
    """
    from .contact_fields import apply_contact_fields, normalize_key

    fields = ensure_form_extra_fields(db)
    unknown = apply_contact_fields(db, contact, data or {}, source=source, dictionary=fields)
    if not keep_unknown or not unknown:
        return unknown

    reserved = {c.name for c in models.Contact.__table__.columns} | _NEVER_STORE
    attributes = dict(contact.attributes or {})
    stored = []
    for raw_key, value in list(unknown.items())[:_MAX_UNKNOWN_FIELDS]:
        key = normalize_key(raw_key)
        if not _ATTRIBUTE_KEY_RE.match(key) or key in reserved:
            continue
        cleaned = _clean_unknown_value(value)
        if cleaned is None:
            continue
        if attributes.get(key) != cleaned:
            attributes[key] = cleaned
            stored.append(key)
    if stored:
        contact.attributes = attributes  # new object so the JSON change is tracked
        logger.info(
            "Contact %s: form field(s) not in the contact field dictionary saved as attributes: %s (%s)",
            contact.email, ", ".join(stored), context or source or "form",
        )
    return unknown


def append_to_text_field(contact: models.Contact, key: str, value: Optional[str], max_len: int = 1000) -> None:
    """Add ``value`` to a comma-separated text attribute (e.g.
    favorite_destinations) unless it is already there (case-insensitive)."""
    value = (value or "").strip()
    if not value:
        return
    attributes = dict(contact.attributes or {})
    current = attributes.get(key)
    if isinstance(current, (list, tuple)):
        current = ", ".join(str(v) for v in current)
    items = [p.strip() for p in re.split(r"[;,]", str(current or "")) if p.strip()]
    if value.lower() in {p.lower() for p in items}:
        return
    items.append(value)
    joined = ", ".join(items)
    if len(joined) > max_len:
        return
    attributes[key] = joined
    contact.attributes = attributes


def set_attribute_if_missing(contact: models.Contact, key: str, value: Any) -> None:
    """Legacy attributes (tipo_de_cliente, bd_newsletter...) are set once and
    never overwritten by a later form."""
    attributes = dict(contact.attributes or {})
    if attributes.get(key) in (None, "", []):
        attributes[key] = value
        contact.attributes = attributes


def inquiry_contact_data(
    *,
    inquiry_type: Optional[str] = None,
    message: Optional[str] = None,
    country: Optional[str] = None,
    city: Optional[str] = None,
    group_size: Any = None,
    interests: Any = None,
    preferred_date: Any = None,
    package_type: Optional[str] = None,
    duration: Optional[str] = None,
) -> Dict[str, Any]:
    """The contact data an inquiry carries, keyed by dictionary key. The
    message is kept as last_inquiry_message (the full history stays on the
    inquiries linked by brevo_contact_id); `description` is never touched."""
    if isinstance(preferred_date, (date, datetime)):
        preferred_date = preferred_date.isoformat()[:10]
    message = (message or "").strip()
    return {
        "country": country,
        "city": city,
        "group_size": group_size,
        "interests": interests,
        "preferred_dates": preferred_date,
        "inquiry_type": inquiry_type,
        "package_type": package_type,
        "duration": duration,
        "last_inquiry_message": message[:_MAX_TEXT] or None,
        "last_inquiry_at": date.today().isoformat() if (message or inquiry_type) else None,
    }

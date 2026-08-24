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
from datetime import datetime, timezone
from typing import Optional
import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

from . import models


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
    existing = db.execute(
        text("SELECT id, status FROM we_travel.contacts WHERE email = :email"),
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

    contact = db.query(models.Contact).filter(models.Contact.email == email).first()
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

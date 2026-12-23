"""Contact profile 23/12 — the guest-profile data the old WeTravel kept for
each traveller and the new CRM contact lacked: structured address, identity
(nationality, date of birth, passport, VAT), preferred language, dietary
needs, interests, emergency contact, relatives and past trips.

Columns live on we_travel.contacts (see form_fields_migrations.COLUMNS);
relatives and past trips are the tables contact_relatives / contact_past_trips.
Trips booked on this platform are NOT copied into past trips: the admin reads
them from the bookings, so they never go stale.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from sqlalchemy import func

logger = logging.getLogger("uvicorn.error")

# contact column -> participant column (same names except the date of birth)
PARTICIPANT_TO_CONTACT = {
    "address_street": "address_street",
    "address_number": "address_number",
    "address_floor": "address_floor",
    "postal_code": "postal_code",
    "city": "city",
    "province": "province",
    "country": "country",
    "nationality": "nationality",
    "passport_number": "passport_number",
    "vat_number": "vat_number",
    "preferred_language": "preferred_language",
    "date_of_birth": "dob",
}


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def fill_from_participant(contact, participant) -> bool:
    """Copy the traveller's details onto the contact, only where the contact
    has nothing yet (an admin's edit is never overwritten). Returns True when
    something changed. Does not commit."""
    changed = False
    for contact_col, part_col in PARTICIPANT_TO_CONTACT.items():
        value = getattr(participant, part_col, None)
        if hasattr(value, "date") and contact_col == "date_of_birth":
            value = value.date()
        if _blank(value) or not _blank(getattr(contact, contact_col, None)):
            continue
        setattr(contact, contact_col, value)
        changed = True
    if _blank(contact.phone) and not _blank(getattr(participant, "phone", None)):
        contact.phone = participant.phone
        changed = True
    return changed


def backfill_contact_profiles(engine) -> int:
    """One-time-ish: contacts created before the profile existed get the
    address / identity of their lead traveller. Idempotent (only fills blanks)."""
    from sqlalchemy.orm import Session
    from . import models

    done = 0
    with Session(engine) as db:
        contacts = db.query(models.Contact).filter(
            models.Contact.email.isnot(None), models.Contact.address_street.is_(None),
            models.Contact.city.is_(None), models.Contact.country.is_(None),
        ).all()
        for contact in contacts:
            email = (contact.email or "").strip().lower()
            if not email:
                continue
            part = (
                db.query(models.BookingParticipant)
                .filter(models.BookingParticipant.email.isnot(None))
                .filter(func.lower(models.BookingParticipant.email) == email)
                .order_by(models.BookingParticipant.is_lead.desc().nullslast())
                .first()
            )
            if part is not None and fill_from_participant(contact, part):
                done += 1
        db.commit()
    logger.info("Contact profile backfill: %s contacts filled from their bookings", done)
    return done


def clean_interests(value: Any) -> Optional[list]:
    """Interests arrive as a list or a comma-separated string."""
    if value is None:
        return None
    if isinstance(value, str):
        value = value.split(",")
    out, seen = [], set()
    for item in value if isinstance(value, (list, tuple)) else []:
        text_ = str(item).strip()[:80]
        if text_ and text_.lower() not in seen:
            seen.add(text_.lower())
            out.append(text_)
    return out


def relative_out(r) -> Dict[str, Any]:
    return {
        "id": r.id, "contact_id": r.contact_id, "first_name": r.first_name, "last_name": r.last_name,
        "relationship": r.relationship_type, "email": r.email, "phone": r.phone,
        "date_of_birth": r.date_of_birth, "is_emergency_contact": bool(r.is_emergency_contact),
        "notes": r.notes,
    }

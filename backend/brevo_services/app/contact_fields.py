"""Contact field dictionary (client feedback 26/11).

brevo.contact_attributes is the single list of contact fields every form,
import and admin screen uses. Each field has a snake_case key (`name`), a
label, a type (text / number / date / boolean / category / multi), a group,
optional choices (`options`) and, for standard fields only, `maps_to_column`:

  * maps_to_column set   -> the value lives in that real brevo.contacts column
  * maps_to_column NULL  -> the value lives in brevo.contacts.attributes[key]

Standard fields (BRIEF decision #8) are seeded idempotently with
is_system=True by ensure_contact_fields() at startup; they cannot be deleted.

apply_contact_fields() is the one writer every service should use to put form
data on a contact (see deliverables/phase0-contract.md for how to call it from
trip-service / tours_service). It never commits: the caller owns the
transaction, exactly like identity.resolve_or_create_contact().
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from . import models

FIELD_GROUPS = {
    "identity": "Identity & contact",
    "preferences": "Preferences & trip interest",
    "business": "Business & origin",
    "consent": "Consent",
    "custom": "Other fields",
}

T = models.ContactAttributeType

# The interests choices are the ones the public "passport" form already offers
# (we_travel_service/app/app.py FormPassportField seed, "interestedIn").
_INTEREST_OPTIONS = [
    "Tours", "Trips", "Student Trips", "Custom Itineraries", "Corporate Journeys",
    "All Architecture Programs",
]

# key, label, type, group, maps_to_column, options
STANDARD_FIELDS = [
    ("first_name", "First name", T.TEXT, "identity", "first_name", None),
    ("last_name", "Last name", T.TEXT, "identity", "last_name", None),
    ("email", "Email", T.TEXT, "identity", "email", None),
    ("phone", "Mobile phone", T.TEXT, "identity", "phone", None),
    ("landline_phone", "Landline phone", T.TEXT, "identity", None, None),
    ("address", "Address", T.TEXT, "identity", None, None),
    # Form fields 01/12: the structured address the booking forms collect.
    ("address_number", "Street number", T.TEXT, "identity", None, None),
    ("address_floor", "Floor / door", T.TEXT, "identity", None, None),
    ("city", "City", T.TEXT, "identity", None, None),
    ("postal_code", "Postal code", T.TEXT, "identity", None, None),
    ("province", "Province / state", T.TEXT, "identity", None, None),
    ("country", "Country", T.TEXT, "identity", "country", None),
    ("language", "Language", T.TEXT, "identity", "language", None),
    ("nationality", "Nationality", T.TEXT, "identity", None, None),
    ("date_of_birth", "Date of birth", T.DATE, "identity", None, None),
    ("passport_number", "Passport / ID number", T.TEXT, "identity", None, None),
    ("interests", "Interests", T.MULTI, "preferences", None, _INTEREST_OPTIONS),
    ("favorite_destinations", "Favourite destinations", T.TEXT, "preferences", None, None),
    ("group_size", "Group size", T.NUMBER, "preferences", None, None),
    ("preferred_dates", "Preferred dates", T.TEXT, "preferences", None, None),
    ("company", "Company", T.TEXT, "business", None, None),
    ("vat_number", "VAT / Tax ID", T.TEXT, "business", None, None),
    ("job_title", "Job title", T.TEXT, "business", None, None),
    ("source", "Source", T.TEXT, "business", None, None),
    ("contact_type", "Contact type", T.TEXT, "business", None, None),
    ("marketing_opt_in", "Newsletter / marketing consent", T.BOOLEAN, "consent", "marketing_opt_in", None),
]

# Common form-field spellings -> dictionary keys (after camelCase -> snake_case).
KEY_ALIASES = {
    "firstname": "first_name",
    "lastname": "last_name",
    "surname": "last_name",
    "e_mail": "email",
    "email_address": "email",
    "mobile": "phone",
    "mobile_phone": "phone",
    "phone_number": "phone",
    "telephone": "phone",
    "landline": "landline_phone",
    "zip": "postal_code",
    "zip_code": "postal_code",
    "zipcode": "postal_code",
    "postcode": "postal_code",
    "post_code": "postal_code",
    "street": "address",
    "address_street": "address",
    "street_address": "address",
    "street_number": "address_number",
    "house_number": "address_number",
    "floor": "address_floor",
    "door": "address_floor",
    "apartment": "address_floor",
    "state": "province",
    "region": "province",
    "passport": "passport_number",
    "dni": "passport_number",
    "vat": "vat_number",
    "tax_id": "vat_number",
    "profession": "job_title",
    "occupation": "job_title",
    "dob": "date_of_birth",
    "birth_date": "date_of_birth",
    "birthdate": "date_of_birth",
    "birthday": "date_of_birth",
    "interested_in": "interests",
    "favourite_destinations": "favorite_destinations",
    "groupsize": "group_size",
    "company_name": "company",
    "jobtitle": "job_title",
    "newsletter": "marketing_opt_in",
    "subscribe_newsletter": "marketing_opt_in",
    "newsletter_opt_in": "marketing_opt_in",
    "marketing_consent": "marketing_opt_in",
}

_TRUE = {"true", "1", "yes", "y", "on", "si", "sí", "oui", "sim"}
_FALSE = {"false", "0", "no", "n", "off", "non", "não", "nao"}


# ───────────────────────────────────────────── seed

def ensure_contact_fields(db: Session) -> None:
    """Idempotently seed the standard fields. Existing rows keep their own
    label/options; only missing pieces are filled in and is_system is set."""
    for index, (key, label, ftype, group, column, options) in enumerate(STANDARD_FIELDS):
        sort_order = (index + 1) * 10
        try:
            row = db.query(models.ContactAttribute).filter(models.ContactAttribute.name == key).first()
            if row is None:
                db.add(models.ContactAttribute(
                    name=key,
                    type=ftype,
                    label=label,
                    field_group=group,
                    options=list(options or []),
                    is_system=True,
                    sort_order=sort_order,
                    maps_to_column=column,
                    created_by="system",
                ))
            else:
                row.is_system = True
                if not row.label:
                    row.label = label
                if not row.field_group:
                    row.field_group = group
                if options and not row.options:
                    row.options = list(options)
                if column and not row.maps_to_column:
                    row.maps_to_column = column
                if not row.sort_order:
                    row.sort_order = sort_order
            db.commit()
        except Exception as exc:  # noqa: BLE001 — one bad row must not stop the rest
            db.rollback()
            print(f"[Warning] Contact field '{key}' not seeded: {exc}")


# ───────────────────────────────────────────── helpers

def normalize_key(raw: str) -> str:
    """"firstName" / "First Name" / "first-name" -> "first_name", then aliases."""
    s = re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", str(raw or "").strip())
    s = re.sub(r"[^a-zA-Z0-9]+", "_", s).strip("_").lower()
    return KEY_ALIASES.get(s, s)


def load_dictionary(db: Session) -> Dict[str, models.ContactAttribute]:
    return {a.name: a for a in db.query(models.ContactAttribute).all()}


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, set, dict)):
        return len(value) == 0
    return False


def _to_text(value: Any) -> str:
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(v).strip() for v in value if str(v).strip())
    return str(value).strip()


def _to_bool(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    s = str(value).strip().lower()
    if s in _TRUE:
        return True
    if s in _FALSE:
        return False
    return None


def _to_number(value: Any) -> Any:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    s = str(value).strip().replace(",", ".")
    try:
        f = float(s)
        return int(f) if f.is_integer() else f
    except ValueError:
        return str(value).strip()  # e.g. "10-15": keep what the person typed


def _to_date(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    s = str(value).strip()
    for parse in (
        lambda v: datetime.fromisoformat(v.replace("Z", "+00:00")).date(),
        lambda v: datetime.strptime(v, "%d/%m/%Y").date(),
        lambda v: datetime.strptime(v, "%d-%m-%Y").date(),
    ):
        try:
            return parse(s).isoformat()
        except ValueError:
            continue
    return s


def _to_list(value: Any) -> list:
    if isinstance(value, (list, tuple, set)):
        items = value
    else:
        items = re.split(r"[;,]", str(value))
    out = []
    for item in items:
        item = str(item).strip()
        if item and item not in out:
            out.append(item)
    return out


def compute_age(date_of_birth: Any, today: Optional[date] = None) -> Optional[int]:
    """Age in whole years from a stored date_of_birth (ISO string or date)."""
    if _is_empty(date_of_birth):
        return None
    try:
        dob = date.fromisoformat(_to_date(date_of_birth))
    except ValueError:
        return None
    today = today or date.today()
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def _grant_consent(db: Session, contact: models.Contact, source: Optional[str]) -> None:
    """Same rule as identity.resolve_or_create_contact: consent is only ever
    granted here, never revoked."""
    if contact.marketing_opt_in:
        return
    is_resubscribe = contact.unsubscribed_at is not None
    contact.marketing_opt_in = True
    contact.consent_at = datetime.now(timezone.utc)
    contact.consent_source = source
    contact.status = models.ContactStatus.SUBSCRIBED
    contact.unsubscribed_at = None
    if contact.id:
        db.add(models.ContactActivity(
            contact_id=contact.id,
            event_type="resubscribed" if is_resubscribe else "subscribed",
            detail={"source": source},
        ))


# ───────────────────────────────────────────── writer

def apply_contact_fields(
    db: Session,
    contact: models.Contact,
    data: Dict[str, Any],
    source: Optional[str] = None,
    *,
    merge_multi: bool = True,
    dictionary: Optional[Dict[str, models.ContactAttribute]] = None,
) -> Dict[str, Any]:
    """Write ``data`` (form keys -> values) onto a brevo.contacts row.

    * Keys are normalised ("firstName" -> "first_name", aliases such as
      "subscribeNewsletter" -> "marketing_opt_in") and looked up in the field
      dictionary.
    * Known keys go to their real column (maps_to_column) or are merged into
      contact.attributes[key] — other attribute keys are never removed.
    * Empty values (None, "", [], {}) are ignored, so real data is never
      overwritten with blanks. email is only written when the contact has none.
      marketing_opt_in can only grant consent (consent_source = ``source``),
      never revoke it.
    * multi fields are merged with the existing values when merge_multi=True.
    * ``source``, when given, is also stored as attributes["source"] if the
      contact has no source yet (first-touch origin).

    Returns {original_key: value} for keys that are not in the dictionary, so
    the caller can keep them elsewhere (e.g. the inquiry message) or offer to
    add them as new fields. Does not commit.
    """
    fields = dictionary if dictionary is not None else load_dictionary(db)
    attributes = dict(contact.attributes or {})
    attributes_changed = False
    unknown: Dict[str, Any] = {}

    for raw_key, value in (data or {}).items():
        key = normalize_key(raw_key)
        field = fields.get(key)
        if field is None:
            if not _is_empty(value):
                unknown[raw_key] = value
            continue
        if _is_empty(value):
            continue

        ftype = field.type.value if hasattr(field.type, "value") else str(field.type or "text")
        if ftype == "boolean":
            coerced = _to_bool(value)
            if coerced is None:
                continue
        elif ftype == "number":
            coerced = _to_number(value)
        elif ftype == "date":
            coerced = _to_date(value)
        elif ftype == "multi":
            coerced = _to_list(value)
            if not coerced:
                continue
        else:  # text / category
            coerced = _to_text(value)
            if not coerced:
                continue

        column = field.maps_to_column
        if column:
            if column == "marketing_opt_in":
                if coerced is True:
                    _grant_consent(db, contact, source)
            elif column == "email":
                if not contact.email:
                    contact.email = str(coerced).strip().lower()
            elif hasattr(models.Contact, column):
                setattr(contact, column, coerced if isinstance(coerced, str) else _to_text(coerced))
            continue

        if ftype == "multi" and merge_multi:
            existing = attributes.get(key)
            coerced = _to_list(list(existing if isinstance(existing, list) else _to_list(existing or "")) + coerced)
        if attributes.get(key) != coerced:
            attributes[key] = coerced
            attributes_changed = True

    if source and "source" in fields and not fields["source"].maps_to_column and _is_empty(attributes.get("source")):
        attributes["source"] = source
        attributes_changed = True

    if attributes_changed:
        contact.attributes = attributes  # new object so the JSON change is tracked
    return unknown

"""Form fields 01/12 — shared helpers for the person / address / billing
fields the public forms collect (booking forms, payment forms, enquiry
forms). Every one of these fields has its own database column; this module
only cleans values and maps form keys onto those columns.

Used by trip-service (inquiries), we_travel public bookings, the Make Your
Own Trip checkout and form_fields_migrations.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Dict, Optional

# Column -> max length, for the structured address every table uses.
ADDRESS_LIMITS = {
    "address_street": 200,
    "address_number": 30,
    "address_floor": 60,
    "postal_code": 20,
    "city": 120,
    "province": 120,
    "country": 120,
}

BILLING_LIMITS = {
    "billing_name": 200,
    "billing_vat_number": 60,
    "billing_street": 200,
    "billing_number": 30,
    "billing_floor": 60,
    "billing_postal_code": 20,
    "billing_city": 120,
    "billing_province": 120,
    "billing_country": 120,
}

# address column -> billing column (lead traveller address => invoice address)
ADDRESS_TO_BILLING = {
    "address_street": "billing_street",
    "address_number": "billing_number",
    "address_floor": "billing_floor",
    "postal_code": "billing_postal_code",
    "city": "billing_city",
    "province": "billing_province",
    "country": "billing_country",
}


def clean(value: Any, max_len: int = 255) -> Optional[str]:
    """Trimmed string, cut to max_len; None for blank / missing values."""
    if value is None:
        return None
    text = str(value).strip()
    return text[:max_len] if text else None


_DMY = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$")


def parse_date(value: Any) -> Optional[date]:
    """date from a date/datetime, 'YYYY-MM-DD[THH:MM…]' or 'DD/MM/YYYY'
    (the sites' display format). None when it can't be read — a malformed
    optional date never fails a booking."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        pass
    m = _DMY.match(text)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


def age_on(birth: Optional[date], on: Optional[date] = None) -> Optional[int]:
    if not birth:
        return None
    on = on or date.today()
    return on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))


_ADDRESS_API = {
    "address_street": "addressStreet",
    "address_number": "addressNumber",
    "address_floor": "addressFloor",
    "postal_code": "postalCode",
    "city": "city",
    "province": "province",
    "country": "country",
}
_BILLING_API = {
    "billing_name": "billingName",
    "billing_vat_number": "billingVatNumber",
    "billing_street": "billingStreet",
    "billing_number": "billingNumber",
    "billing_floor": "billingFloor",
    "billing_postal_code": "billingPostalCode",
    "billing_city": "billingCity",
    "billing_province": "billingProvince",
    "billing_country": "billingCountry",
}


def _pick(source: Any, mapping: Dict[str, str], limits: Dict[str, int]) -> Dict[str, Optional[str]]:
    """{column: cleaned value} reading each field by its camelCase API name
    (public booking API) or its snake_case column name (MOT API)."""
    def get(name: str):
        if source is None:
            return None
        if isinstance(source, dict):
            return source.get(name)
        return getattr(source, name, None)

    return {
        column: clean(get(api_name) if get(api_name) is not None else get(column), limits[column])
        for column, api_name in mapping.items()
    }


def address_columns(source: Any) -> Dict[str, Optional[str]]:
    """Structured address (street, number, floor/door, postal code, city,
    province/state, country) as {column: value}."""
    return _pick(source, _ADDRESS_API, ADDRESS_LIMITS)


def billing_columns(source: Any) -> Dict[str, Optional[str]]:
    """Invoice details (name/company, VAT, structured address) as {column: value}."""
    return _pick(source, _BILLING_API, BILLING_LIMITS)


def billing_with_fallback(billing: Dict[str, Optional[str]], lead_address: Dict[str, Optional[str]],
                          lead_name: Optional[str], lead_vat: Optional[str] = None) -> Dict[str, Optional[str]]:
    """Billing details; when the form sent no billing address the lead
    traveller's address (and name / VAT) is the invoice address."""
    out = dict(billing)
    has_billing_address = any(out.get(c) for c in ADDRESS_TO_BILLING.values())
    if not has_billing_address:
        for addr_col, bill_col in ADDRESS_TO_BILLING.items():
            out[bill_col] = lead_address.get(addr_col)
    if not out.get("billing_name"):
        out["billing_name"] = clean(lead_name, BILLING_LIMITS["billing_name"])
    if not out.get("billing_vat_number"):
        out["billing_vat_number"] = clean(lead_vat, BILLING_LIMITS["billing_vat_number"])
    return out


def format_address(cols: Dict[str, Optional[str]], keys=("address_street", "address_number", "address_floor",
                                                            "postal_code", "city", "province", "country")) -> Optional[str]:
    """One-line address ("Calle Mayor 5, 2º 1ª, 08001 Barcelona, Barcelona, Spain")."""
    street = " ".join(v for v in (cols.get(keys[0]), cols.get(keys[1])) if v)
    town = " ".join(v for v in (cols.get(keys[3]), cols.get(keys[4])) if v)
    parts = [street, cols.get(keys[2]), town, cols.get(keys[5]), cols.get(keys[6])]
    line = ", ".join(p for p in parts if p)
    return line or None


# ── Inquiry forms: admin-added CMS fields whose key is a real column ─────────
# Keys are compared after camelCase -> snake_case and lower-casing. The values
# are the trip.inquiries columns. Contact-dictionary keys (brevo
# contact_fields.STANDARD_FIELDS) are included so a field picked from the
# admin "Database field" list lands in the inquiry column too.
INQUIRY_FIELD_COLUMNS = {
    "address": "address_street",
    "street": "address_street",
    "address_street": "address_street",
    "street_address": "address_street",
    "address_number": "address_number",
    "street_number": "address_number",
    "house_number": "address_number",
    "st_number": "address_number",
    "address_floor": "address_floor",
    "floor": "address_floor",
    "door": "address_floor",
    "apartment": "address_floor",
    "address_line2": "address_floor",
    "postal_code": "postal_code",
    "postcode": "postal_code",
    "post_code": "postal_code",
    "zip": "postal_code",
    "zip_code": "postal_code",
    "zipcode": "postal_code",
    "city": "city",
    "town": "city",
    "province": "province",
    "state": "province",
    "region": "province",
    "country": "country",
    "date_of_birth": "date_of_birth",
    "dob": "date_of_birth",
    "birth_date": "date_of_birth",
    "birthdate": "date_of_birth",
    "birthday": "date_of_birth",
    "nationality": "nationality",
    "passport_number": "passport_number",
    "passport": "passport_number",
    "passport_dni": "passport_number",
    "dni": "passport_number",
    "id_number": "passport_number",
    "vat_number": "vat_number",
    "vat": "vat_number",
    "tax_id": "vat_number",
    "nif": "vat_number",
    "company": "company",
    "company_name": "company",
    "profession": "profession",
    "occupation": "profession",
    "job_title": "profession",
    "favorite_destinations": "favorite_destinations",
    "favourite_destinations": "favorite_destinations",
    "interests": "interests",
    "interested_in": "interests",
    "destination": "destination",
    "duration": "duration",
    "package_type": "package_type",
}

INQUIRY_COLUMN_LIMITS = {
    **{k: v for k, v in ADDRESS_LIMITS.items()},
    "nationality": 120,
    "passport_number": 40,
    "vat_number": 60,
    "company": 200,
    "profession": 120,
    "favorite_destinations": 500,
    "interests": 500,
    "destination": 255,
    "duration": 50,
    "package_type": 100,
}

# camelCase boundaries only, so acronyms stay whole ("VAT" -> "vat", "postalCode" -> "postal_code").
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def _snake(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _CAMEL.sub("_", str(key).strip()).lower()).strip("_")


def inquiry_columns_from_fields(fields: Any) -> Dict[str, Any]:
    """{column: value} for the CMS answers whose key is an inquiry column."""
    if not isinstance(fields, dict):
        return {}
    out: Dict[str, Any] = {}
    for key, value in fields.items():
        column = INQUIRY_FIELD_COLUMNS.get(_snake(key))
        if not column or column in out:
            continue
        if isinstance(value, (list, tuple)):
            value = ", ".join(str(v).strip() for v in value if v is not None and str(v).strip())
        if column == "date_of_birth":
            parsed = parse_date(value)
            if parsed:
                out[column] = parsed
            continue
        cleaned = clean(value, INQUIRY_COLUMN_LIMITS.get(column, 255))
        if cleaned:
            out[column] = cleaned
    return out

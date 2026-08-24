"""
One-off migration: import the client's SuiteCRM contacts (artchitectours.com)
from a mysqldump .sql file into we_travel_service's contacts table.

Usage (run from repo root):
    python backend/migrate_contacts.py [path/to/jpuig_crm_dump.sql]

Reads `contacts` (deleted=0 only — active contacts), joins:
  - email_addresses / email_addr_bean_rel  -> primary email
  - accounts_contacts / accounts           -> company name
  - phone_mobile/work/home/other/fax       -> phone (primary) + landline_phone (secondary)
  - primary_address_*                      -> a single formatted address string
  - lead_source                            -> source (falls back to "Legacy CRM Import")
  - description                            -> description
  - accounts_contacts presence             -> status (CUSTOMER if linked to a company, else LEAD)
"""
import sys
import os
import re
import datetime

sys.path.insert(0, os.getcwd())
import dotenv
dotenv.load_dotenv()

DEFAULT_SQL_PATH = (
    r"C:\Users\91850\OneDrive\Documents\Desktop\hirelexa\client_data"
    r"\jpuig_crm_2026-08-18_22-34-35.sql"
)

# ---------------------------------------------------------------------------
# Generic mysqldump INSERT-statement parser (same approach as migrate_blog_posts.py)
# ---------------------------------------------------------------------------

def iter_tuples(values_blob):
    i, n = 0, len(values_blob)
    while i < n:
        while i < n and values_blob[i] in " \n\t,":
            i += 1
        if i >= n or values_blob[i] != "(":
            break
        depth, start, in_str, j = 0, i, False, i
        while j < n:
            c = values_blob[j]
            if in_str:
                if c == "\\":
                    j += 2
                    continue
                if c == "'":
                    in_str = False
                j += 1
                continue
            if c == "'":
                in_str = True
                j += 1
                continue
            if c == "(":
                depth += 1
                j += 1
                continue
            if c == ")":
                depth -= 1
                j += 1
                if depth == 0:
                    break
                continue
            j += 1
        yield values_blob[start + 1:j - 1]
        i = j


def split_tuple(s):
    fields, buf, in_str, i, n = [], [], False, 0, len(s)
    while i < n:
        c = s[i]
        if in_str:
            if c == "\\" and i + 1 < n:
                buf.append(c)
                buf.append(s[i + 1])
                i += 2
                continue
            if c == "'":
                in_str = False
                buf.append(c)
                i += 1
                continue
            buf.append(c)
            i += 1
            continue
        if c == "'":
            in_str = True
            buf.append(c)
            i += 1
            continue
        if c == ",":
            fields.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(c)
        i += 1
    fields.append("".join(buf))
    return fields


def mysql_unescape(s):
    mapping = {"'": "'", '"': '"', "\\": "\\", "n": "\n", "r": "\r", "0": "\0", "Z": "\x1a", "t": "\t"}
    out, i, n = [], 0, len(s)
    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n:
            out.append(mapping.get(s[i + 1], s[i + 1]))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def unquote(v):
    v = v.strip()
    if v == "NULL":
        return None
    if v.startswith("'") and v.endswith("'") and len(v) >= 2:
        return mysql_unescape(v[1:-1])
    return v


def parse_table(text, table_name, columns, key_col="id"):
    pattern = re.compile(
        r"INSERT INTO `%s`[^V]*VALUES\s*(.*?);\n" % re.escape(table_name), re.DOTALL
    )
    rows = {}
    for blob in pattern.findall(text):
        for tup in iter_tuples(blob):
            fields = split_tuple(tup)
            if len(fields) != len(columns):
                continue
            d = {col: unquote(val) for col, val in zip(columns, fields)}
            rows[d[key_col]] = d
    return rows


CONTACT_COLS = [
    "id", "date_entered", "date_modified", "modified_user_id", "created_by", "description", "deleted",
    "assigned_user_id", "salutation", "first_name", "last_name", "title", "department", "do_not_call",
    "phone_home", "phone_mobile", "phone_work", "phone_other", "phone_fax", "primary_address_street",
    "primary_address_city", "primary_address_state", "primary_address_postalcode", "primary_address_country",
    "alt_address_street", "alt_address_city", "alt_address_state", "alt_address_postalcode", "alt_address_country",
    "assistant", "assistant_phone", "lead_source", "reports_to_id", "birthdate", "campaign_id",
]
EMAIL_COLS = ["id", "email_address", "email_address_caps", "invalid_email", "opt_out", "date_created", "date_modified", "deleted"]
EMAIL_REL_COLS = ["id", "email_address_id", "bean_id", "bean_module", "primary_address", "reply_to_address", "date_created", "date_modified", "deleted"]
ACCOUNTS_CONTACTS_COLS = ["id", "contact_id", "account_id", "date_modified", "deleted"]
ACCOUNTS_COLS_MIN = ["id", "name"]  # only need id + name; parsed with a dedicated narrow query below


def parse_accounts_names(text):
    """`accounts` has ~90 columns across SuiteCRM versions; we only need id -> name,
    so pull those two fields positionally (id is always field 0, name is field 1)."""
    pattern = re.compile(r"INSERT INTO `accounts`[^V]*VALUES\s*(.*?);\n", re.DOTALL)
    names = {}
    for blob in pattern.findall(text):
        for tup in iter_tuples(blob):
            fields = split_tuple(tup)
            if len(fields) < 8:
                continue
            acc_id = unquote(fields[0])
            deleted = unquote(fields[7])
            name = unquote(fields[1])
            if deleted == "0" and acc_id and name:
                names[acc_id] = name
    return names


def format_address(r):
    parts = [
        r.get("primary_address_street"),
        r.get("primary_address_city"),
        r.get("primary_address_state"),
        r.get("primary_address_postalcode"),
        r.get("primary_address_country"),
    ]
    parts = [p.strip() for p in parts if p and p.strip()]
    return ", ".join(parts) or None


def parse_wp_datetime(value):
    if not value or value.startswith("0000-00-00"):
        return None
    try:
        dt = datetime.datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        return dt.replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def load_dump(sql_path):
    with open(sql_path, encoding="utf-8", errors="replace") as f:
        text = f.read()

    print(f"Parsing {sql_path} ...")
    contacts = parse_table(text, "contacts", CONTACT_COLS)
    emails = parse_table(text, "email_addresses", EMAIL_COLS)
    email_rels = parse_table(text, "email_addr_bean_rel", EMAIL_REL_COLS)
    acc_contacts = parse_table(text, "accounts_contacts", ACCOUNTS_CONTACTS_COLS)
    account_names = parse_accounts_names(text)
    print(
        f"  contacts={len(contacts)} email_addresses={len(emails)} email_addr_bean_rel={len(email_rels)} "
        f"accounts_contacts={len(acc_contacts)} accounts(named)={len(account_names)}"
    )
    return contacts, emails, email_rels, acc_contacts, account_names


def build_contacts(sql_path):
    contacts, emails, email_rels, acc_contacts, account_names = load_dump(sql_path)

    # primary email per contact
    email_by_contact = {}
    for rel in email_rels.values():
        if rel["bean_module"] != "Contacts" or rel["deleted"] != "0":
            continue
        e = emails.get(rel["email_address_id"])
        if not e or not (e["email_address"] or "").strip():
            continue
        addr = e["email_address"].strip()
        cid = rel["bean_id"]
        if rel["primary_address"] == "1" or cid not in email_by_contact:
            email_by_contact[cid] = addr

    # company name per contact (first active account link)
    company_by_contact = {}
    for ac in acc_contacts.values():
        if ac["deleted"] != "0" or ac["contact_id"] in company_by_contact:
            continue
        name = account_names.get(ac["account_id"])
        if name:
            company_by_contact[ac["contact_id"]] = name

    out = []
    for cid, r in contacts.items():
        if r["deleted"] != "0":
            continue

        phones = []
        for key in ["phone_mobile", "phone_work", "phone_home", "phone_other", "phone_fax"]:
            v = (r.get(key) or "").strip()
            if v and v not in phones:
                phones.append(v)

        company = company_by_contact.get(cid)

        out.append({
            "crm_contact_id": cid,
            "first_name": (r["first_name"] or "").strip() or None,
            "last_name": (r["last_name"] or "").strip() or None,
            "email": email_by_contact.get(cid),
            "phone": phones[0] if phones else None,
            "landline_phone": phones[1] if len(phones) > 1 else None,
            "status": "CUSTOMER" if company else "LEAD",
            "source": r["lead_source"] or "Legacy CRM Import",
            "company": company,
            "job_title": (r["title"] or "").strip() or None,
            "address": format_address(r),
            "description": (r["description"] or "").strip() or None,
            "created_at": parse_wp_datetime(r["date_entered"]),
            "updated_at": parse_wp_datetime(r["date_modified"]),
        })
    return out


def main():
    sql_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SQL_PATH
    contacts = build_contacts(sql_path)
    print(f"Built {len(contacts)} active contact records to migrate.")

    from sqlalchemy import text
    from backend.we_travel_service.app import db_config, models

    db = db_config.SessionLocal()
    try:
        existing = db.query(models.Contact).count()
        if existing:
            print(f"we_travel.contacts already has {existing} rows — truncating before import.")
            db.execute(text("TRUNCATE TABLE we_travel.contacts CASCADE"))
            db.commit()

        for record in contacts:
            db.add(models.Contact(**record))
        db.commit()
        count = db.query(models.Contact).count()
        print(f"Inserted. we_travel.contacts now has {count} rows.")
    finally:
        db.close()


if __name__ == "__main__":
    main()

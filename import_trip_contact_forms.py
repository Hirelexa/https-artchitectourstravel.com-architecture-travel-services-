"""
Imports trip_contact_forms_data.json into we_travel_service's CMS "decoupled
forms" tables (form_contact_fields, form_newsletter_fields,
form_passport_fields + their *_translations tables), then translates any
newly-imported fields into Spanish/French.

This is a pure import: all field data (names, labels, field types, required
flags, options) lives in trip_contact_forms_data.json, not in this script.
This script only runs the queries that load that data in.

Why this exists: the admin portal's Content > Forms > Trips module and the
trips portal's contact page (#form / #newsletter / #passport) both already
read from these tables via we_travel_service's existing /cms/forms API — the
tables are just currently empty, so the admin UI shows "0 fields" and the
trips portal silently falls back to hardcoded markup. No existing model,
route, or CRUD code is touched — this only inserts rows into tables that
already exist (backend/we_travel_service/app/models.py: FormContactField,
FormNewsletterField, FormPassportField and their *Translation siblings).
Safe to re-run: fields are matched by name and skipped if already present.

IMPORTANT: this connects to whatever database DATABASE_URL / POSTGRES_*
env vars resolve to. Point those at the PRODUCTION database (the one
backing https://3-111-170-250.sslip.io) before running this against
production — the local ATAT_backend/.env defaults to a local Postgres
instance.

Usage:
    python import_trip_contact_forms.py
"""
import json
import os
import re
import time
import urllib.parse
import uuid

import psycopg2
import requests
from dotenv import load_dotenv

load_dotenv()

DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trip_contact_forms_data.json")

# Mirrors backend/we_travel_service/app/translator.py's SUPPORTED_LANGUAGES,
# scoped to the two languages the admin's "Trips" module language switcher
# offers beyond English (A-T-T/src/pages/ContentPage.jsx), and to exactly
# what crud.create_decoupled_field() already pre-translates new fields into.
TARGET_LANGUAGES = {"ESP": "es", "FRA": "fr"}


def load_forms_data() -> dict:
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        return json.load(f)["forms"]


def get_connection():
    db_url = os.getenv("DATABASE_URL")
    if db_url:
        m = re.match(r"postgresql(?:\+psycopg2)?://([^:]+):([^@]+)@([^:]+):(\d+)/(.+)", db_url)
        if m:
            user, password, host, port, dbname = m.groups()
            return psycopg2.connect(dbname=dbname, user=user, password=password, host=host, port=port)

    user = os.getenv("POSTGRES_USER", "postgres")
    password = os.getenv("POSTGRES_PASSWORD", "akarsh123")
    host = os.getenv("POSTGRES_HOST", "localhost")
    port = os.getenv("POSTGRES_PORT", "5432")
    dbname = os.getenv("POSTGRES_DB", "ATT_DB")
    return psycopg2.connect(dbname=dbname, user=user, password=password, host=host, port=port)


def translate_text(text: str, target_lang_code: str) -> str:
    """Same free Google Translate call backend/we_travel_service/app/translator.py
    already uses for every admin-created CMS form field — reused here verbatim
    so imported fields get translations the same way, not a different mechanism."""
    if not text or not text.strip():
        return text
    try:
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

        url = (
            "https://translate.googleapis.com/translate_a/single"
            f"?client=gtx&sl=en&tl={target_lang_code}&dt=t&q={urllib.parse.quote(text)}"
        )
        response = requests.get(url, timeout=5, verify=False)
        if response.status_code == 200:
            res_json = response.json()
            return "".join(part[0] for part in res_json[0] if part and part[0])
    except Exception as e:
        print(f"  [translate] '{text}' -> {target_lang_code} failed: {e}")
    return text


# ── Import query 1: load field rows from trip_contact_forms_data.json ───
def import_form_fields(cur, forms_data: dict):
    imported = []
    for form_key, form in forms_data.items():
        table = form["fields_table"]
        cur.execute(f"SELECT name FROM we_travel.{table}")
        existing_names = {row[0] for row in cur.fetchall()}

        cur.execute(f"SELECT COALESCE(MAX(sort_order), -1) FROM we_travel.{table}")
        next_sort = cur.fetchone()[0] + 1

        count_new = 0
        for field in form["fields"]:
            if field["name"] in existing_names:
                continue
            field_id = str(uuid.uuid4())
            options_json = json.dumps(field["options"]) if field["options"] is not None else None
            cur.execute(
                f"""INSERT INTO we_travel.{table}
                    (id, name, label, field_type, required, options_json, sort_order)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (field_id, field["name"], field["label"], field["field_type"], field["required"], options_json, next_sort),
            )
            next_sort += 1
            count_new += 1
            imported.append((form_key, field_id, field))

        print(f"[{form_key}] imported {count_new} field(s), {len(existing_names)} already present, skipped.")
    return imported


# ── Import query 2: translate the newly-imported fields into ESP / FRA ──
def import_translations(cur, forms_data: dict, imported_fields: list):
    for form_key, field_id, field in imported_fields:
        table = forms_data[form_key]["translations_table"]
        for lang_code, google_code in TARGET_LANGUAGES.items():
            label_t = translate_text(field["label"], google_code)

            options_t = None
            if field["options"]:
                translated_opts = []
                for opt in field["options"]:
                    if "::" in opt:
                        value, label = opt.split("::", 1)
                        translated_opts.append(f"{value}::{translate_text(label, google_code)}")
                    else:
                        translated_opts.append(translate_text(opt, google_code))
                options_t = json.dumps(translated_opts)

            cur.execute(
                f"""INSERT INTO we_travel.{table}
                    (id, field_id, language, label, options_json)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (field_id, language) DO NOTHING""",
                (str(uuid.uuid4()), field_id, lang_code, label_t, options_t),
            )
            time.sleep(0.2)  # polite pacing against the unauthenticated Google Translate endpoint

        print(f"[{form_key}] translated '{field['name']}' -> {', '.join(TARGET_LANGUAGES)}")


def import_via_api(api_base_url: str, admin_email: str = None, admin_password: str = None, token: str = None):
    """Import forms using the HTTP API of a remote/hosted production backend."""
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    session = requests.Session()
    session.verify = False

    if not token:
        if not admin_email or not admin_password:
            print("[API Import] Admin email and password are required for API import.")
            return
        print(f"[API Import] Logging into {api_base_url}/auth/login as {admin_email}...")
        login_res = session.post(f"{api_base_url}/auth/login", json={"email": admin_email, "password": admin_password})
        if login_res.status_code != 200:
            print(f"[API Import] Login failed ({login_res.status_code}): {login_res.text}")
            return
        token = login_res.json().get("access_token")
        print("[API Import] Successfully authenticated!")

    session.headers.update({"Authorization": f"Bearer {token}"})
    forms_data = load_forms_data()

    for form_key, form_info in forms_data.items():
        print(f"\n--- Importing '{form_key}' form via API ---")
        get_res = session.get(f"{api_base_url}/cms/forms/{form_key}?lang=ENG")
        existing_names = set()
        if get_res.status_code == 200:
            existing_fields = get_res.json().get("fields", [])
            existing_names = {f["name"] for f in existing_fields}

        count_new = 0
        for field in form_info["fields"]:
            if field["name"] in existing_names:
                print(f"  Field '{field['name']}' already exists, skipping.")
                continue

            payload = {
                "name": field["name"],
                "label": field["label"],
                "field_type": field["field_type"],
                "required": field["required"],
                "options": field["options"]
            }
            
            success = False
            for attempt in range(3):
                post_res = session.post(f"{api_base_url}/cms/forms/{form_key}/fields?lang=ENG", json=payload)
                if post_res.status_code in (200, 201):
                    count_new += 1
                    print(f"  + Added field '{field['name']}' ({field['label']}) [auto-translated to ESP & FRA]")
                    success = True
                    break
                else:
                    print(f"  x Attempt {attempt+1} failed for '{field['name']}': {post_res.status_code}. Retrying in 2s...")
                    time.sleep(2.0)

            time.sleep(1.2)

        print(f"[{form_key}] Imported {count_new} field(s) via API.")


def main():
    import sys
    forms_data = load_forms_data()

    if "--api" in sys.argv or os.getenv("IMPORT_VIA_API") == "true":
        api_base = os.getenv("PROD_API_BASE_URL", "https://3-111-170-250.sslip.io/we-travel/api/v1")
        email = os.getenv("ADMIN_EMAIL")
        password = os.getenv("ADMIN_PASSWORD")
        token = os.getenv("ADMIN_TOKEN")
        
        if not (token or (email and password)):
            print("\n=== API Import Mode ===")
            print(f"Target API: {api_base}")
            email = email or input("Enter Admin Email: ")
            import getpass
            password = password or getpass.getpass("Enter Admin Password: ")
        
        import_via_api(api_base, admin_email=email, admin_password=password, token=token)
        return

    conn = get_connection()
    try:
        cur = conn.cursor()

        print("=== Import query 1: loading form fields from trip_contact_forms_data.json ===")
        imported_fields = import_form_fields(cur, forms_data)
        conn.commit()

        if imported_fields:
            print("\n=== Import query 2: translating newly-imported fields into Spanish (ESP) and French (FRA) ===")
            import_translations(cur, forms_data, imported_fields)
            conn.commit()
        else:
            print("\nNo new fields were imported — nothing to translate.")

        cur.close()
        print("\nDone.")
    except Exception as e:
        conn.rollback()
        print(f"Failed, rolled back: {e}")
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()


import sys
import os

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", "we_travel_service"))

from app.db_config import SessionLocal
from app.crud import list_decoupled_forms

db = SessionLocal()
try:
    for lang in ['ENG', 'ESP', 'FRA']:
        forms = list_decoupled_forms(db, lang=lang)
        print(f"=== Language: {lang} ===")
        for form in forms:
            print(f"Form: {form['title']} ({form['form_key']}) -> {len(form['fields'])} fields")
            for field in form['fields'][:3]:
                print(f"  - {field['name']} ({field['field_type']}): label='{field['label']}', options={field['options']}")
finally:
    db.close()

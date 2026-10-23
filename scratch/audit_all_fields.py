import sys
from dotenv import load_dotenv
load_dotenv('C:/Users/HP/Documents/GitHub/https-artchitectourstravel.com-architecture-travel-services-/.env')
import urllib.request, json

# Exact TRIPS_PAGE_CONFIGS from ContentPage.jsx
TRIPS_CONFIGS = {
    "home": [
        ("header_marquee", ["title", "subtitle", "image_url"]),
        ("hero", ["title", "subtitle", "media_json", "body"]),
        ("architecture_trips_club", ["title", "subtitle", "media_json", "image_url", "body"]),
        ("map_marquee_top", ["title", "subtitle", "image_url"]),
        ("map_marquee_bottom", ["title", "subtitle", "image_url"]),
        ("scheduled_packages", ["title", "subtitle", "body", "image_url"]),
        ("build_your_trip", ["title", "subtitle", "body"]),
        ("build_your_trip_cta", ["title", "subtitle", "body"]),
        ("customize_your_trip", ["title", "subtitle", "body"]),
        ("proposed_trips", ["title", "subtitle", "body"]),
        ("faq", ["subtitle", "title", "body"]),
        ("newsletter", ["title", "subtitle", "body"]),
    ],
    "trips": [
        ("map_labels", ["title", "subtitle", "body"]),
        ("map_marquee_top", ["title", "subtitle", "image_url"]),
        ("map_marquee_bottom", ["title", "subtitle", "image_url"]),
    ],
    "club": [
        ("hero", ["subtitle", "title", "body", "image_url"]),
        ("privileges", ["title", "subtitle", "body"]),
        ("membership_cta", ["title", "subtitle", "body"]),
    ],
    "services": [
        ("group-trips", ["title", "body", "image_url"]),
        ("group-trips_narrative", ["body"]),
        ("group-trips_callouts", []),
        ("group-trips_extra", ["body"]),
        ("group-trips_care", []),
        ("group-trips_cta", ["subtitle", "title", "body"]),
        ("custom-itineraries", ["title", "body", "image_url"]),
        ("custom-itineraries_narrative", ["body"]),
        ("custom-itineraries_callouts", []),
        ("custom-itineraries_extra", ["body"]),
        ("custom-itineraries_care", []),
        ("custom-itineraries_cta", ["subtitle", "title", "body"]),
        ("corporate", ["title", "body", "image_url"]),
        ("corporate_narrative", ["body"]),
        ("corporate_collectives", ["title"]),
        ("corporate_care", []),
        ("corporate_cta", ["subtitle", "title", "body"]),
        ("what_we_handle", ["subtitle", "title"]),
    ],
    "about": [
        ("hero", ["subtitle", "title", "body", "image_url"]),
        ("mission", ["title", "body"]),
        ("logo_marquee", ["subtitle", "title"]),
        ("network", ["title"]),
        ("network_links", ["subtitle"]),
        ("csr_intro", ["title", "subtitle", "body"]),
        ("csr_unicef", ["title", "subtitle"]),
        ("csr_unicef_images", []),
        ("csr_unicef_stats", []),
        ("csr_co2", ["title", "subtitle", "body"]),
        ("csr_co2_images", []),
        ("csr_co2_table", []),
        ("csr_principles", []),
        ("clients_intro", ["subtitle", "title", "body"]),
        ("clients_featured", ["title"]),
        ("clients_list", []),
        ("clients_cta", ["subtitle", "title"]),
        ("booking_intro", ["subtitle", "title", "body"]),
        ("booking_travel_rules", []),
        ("booking_travel_penalties", ["subtitle", "body"]),
        ("booking_tours_rules", []),
        ("booking_tours_penalties", ["subtitle", "body"]),
        ("booking_legal", []),
    ],
    "contact": [
        ("hero", ["title", "image_url"]),
        ("info", ["title", "subtitle", "body"]),
        ("worldwide", ["subtitle", "title", "image_url"]),
        ("passport", ["subtitle", "title", "body", "image_url"]),
        ("passport_trips", []),
        ("passport_visits", []),
        ("social", []),
        ("newsletter", ["title", "subtitle"]),
    ],
    "global-header": [
        ("marquee", ["title", "subtitle", "image_url"]),
    ],
    "global-footer": [
        ("copyright", ["title"]),
    ],
}

print("=== DETAILED CMS AUDIT (ENG) ===")
for slug, sections in TRIPS_CONFIGS.items():
    url = f"http://localhost:8000/we-travel/api/v1/cms/pages/{slug}?lang=ENG"
    try:
        data = json.loads(urllib.request.urlopen(url).read().decode('utf-8'))
        db_sections = {s['section_key']: s for s in data.get('sections', [])}
        print(f"\nPAGE: [{slug}] (DB has {len(db_sections)} sections)")
        for sec_key, fields in sections:
            if sec_key not in db_sections:
                print(f"  [MISSING SECTION] {sec_key} -> COMPLETELY EMPTY (fields: {fields})")
            else:
                sec = db_sections[sec_key]
                empty_fields = []
                filled_fields = []
                for f in fields:
                    val = sec.get(f)
                    if val is None or val == "":
                        empty_fields.append(f)
                    else:
                        filled_fields.append(f)
                items_cnt = len(sec.get('items', []))
                print(f"  [OK] {sec_key}: filled={filled_fields}, empty={empty_fields}, items={items_cnt}")
    except Exception as e:
        print(f"\nPAGE: [{slug}] ERROR: {e}")

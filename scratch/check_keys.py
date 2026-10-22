import urllib.request, json

# Keys from ContentPage.jsx
TRIPS_PAGE_CONFIGS = {
    "home": [
        "header_marquee", "hero", "architecture_trips_club", "map_marquee_top",
        "map_marquee_bottom", "scheduled_packages", "build_your_trip",
        "build_your_trip_cta", "customize_your_trip", "proposed_trips", "faq", "newsletter"
    ],
    "trips": [
        "map_labels", "map_marquee_top", "map_marquee_bottom"
    ],
    "club": [
        "hero", "privileges", "membership_cta"
    ],
    "services": [
        "group-trips", "group-trips_narrative", "group-trips_callouts", "group-trips_extra",
        "group-trips_care", "group-trips_cta", "custom-itineraries", "custom-itineraries_narrative",
        "custom-itineraries_callouts", "custom-itineraries_extra", "custom-itineraries_care",
        "custom-itineraries_cta", "corporate", "corporate_narrative", "corporate_collectives",
        "corporate_care", "corporate_cta", "what_we_handle"
    ],
    "about": [
        "hero", "mission", "network", "network_links", "clients_intro", "clients_featured",
        "clients_list", "clients_cta", "csr_intro", "csr_principles", "csr_unicef",
        "csr_unicef_stats", "csr_unicef_images", "csr_co2", "csr_co2_images",
        "csr_co2_table", "booking_intro", "booking_travel_rules", "booking_travel_penalties",
        "booking_tours_rules", "booking_tours_penalties", "booking_legal", "logo_marquee"
    ],
    "contact": [
        "hero", "info", "worldwide", "passport", "passport_trips", "passport_visits", "social", "newsletter"
    ],
    "global-header": [
        "marquee"
    ],
    "global-footer": [
        "copyright"
    ]
}

print("=== CHECKING SECTION KEYS MATCHING ===")
for slug, cfg_keys in TRIPS_PAGE_CONFIGS.items():
    url = f"http://localhost:8000/we-travel/api/v1/cms/pages/{slug}?lang=ENG"
    try:
        data = json.loads(urllib.request.urlopen(url).read().decode('utf-8'))
        db_keys = [sec['section_key'] for sec in data.get('sections', [])]
        db_map = {sec['section_key']: sec for sec in data.get('sections', [])}
        
        missing_in_db = [k for k in cfg_keys if k not in db_map]
        extra_in_db = [k for k in db_keys if k not in cfg_keys]
        matched = [k for k in cfg_keys if k in db_map]
        
        print(f"\nPage [{slug}]: {len(matched)}/{len(cfg_keys)} matched")
        if missing_in_db:
            print(f"  MISSING IN DB: {missing_in_db}")
        if extra_in_db:
            print(f"  EXTRA IN DB (not in config): {extra_in_db}")
            
        for k in matched:
            sec = db_map[k]
            # Check if fields are empty
            fields_empty = not sec.get('title') and not sec.get('subtitle') and not sec.get('body') and not sec.get('image_url') and not sec.get('media_json') and len(sec.get('items', [])) == 0
            if fields_empty:
                print(f"  SECTION [{k}] IS COMPLETELY EMPTY IN DB!")
    except Exception as e:
        print(f"Page [{slug}] ERROR: {e}")

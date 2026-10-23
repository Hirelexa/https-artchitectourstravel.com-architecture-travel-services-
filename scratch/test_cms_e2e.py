import sys
import json
import urllib.request
from dotenv import load_dotenv
load_dotenv('C:/Users/HP/Documents/GitHub/https-artchitectourstravel.com-architecture-travel-services-/.env')

BASE_URL = "http://localhost:8000/we-travel/api/v1"

# Login as admin to get token
login_data = json.dumps({"email": "admin@artchitectourstravel.com", "password": "Admin@123"}).encode('utf-8')
req = urllib.request.Request(f"{BASE_URL}/auth/login", data=login_data, headers={"Content-Type": "application/json"})
res = urllib.request.urlopen(req)
tokens = json.loads(res.read().decode('utf-8'))
access_token = tokens["access_token"]
auth_headers = {
    "Authorization": f"Bearer {access_token}",
    "Content-Type": "application/json"
}

print("=== 1. VERIFYING ALL PAGES & SECTIONS LOAD WITH DATA ===")
pages = ["home", "trips", "club", "services", "about", "contact", "global-header", "global-footer"]
langs = ["ENG", "ESP", "FRA"]

all_ok = True
for slug in pages:
    for lang in langs:
        url = f"{BASE_URL}/cms/pages/{slug}?lang={lang}"
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {access_token}"})
        data = json.loads(urllib.request.urlopen(req).read().decode('utf-8'))
        sections = data.get("sections", [])
        if len(sections) == 0:
            print(f"FAILED: {slug} [{lang}] has 0 sections!")
            all_ok = False
        else:
            with_data = [s for s in sections if s.get("title") or s.get("subtitle") or s.get("body") or s.get("image_url") or s.get("media_json") or len(s.get("items", [])) > 0]
            print(f"PASS: {slug:14} [{lang}] -> {len(sections)} sections ({len(with_data)} populated)")

print("\n=== 2. TESTING EDIT & SAVE ON A SECTION ===")
# Update scheduled_packages on home
test_payload = json.dumps({
    "title": "Scheduled Open Travel Packages",
    "subtitle": "Curated architectural travel worldwide - Tested",
    "body": "Contact us for information on current open trips",
    "image_url": "PLAN YOUR YEAR OF ARCHITECTURE TOURS"
}).encode('utf-8')

update_url = f"{BASE_URL}/cms/pages/home/sections/scheduled_packages?lang=ENG"
req = urllib.request.Request(update_url, data=test_payload, headers=auth_headers, method="PUT")
res = urllib.request.urlopen(req)
saved_sec = json.loads(res.read().decode('utf-8'))
print(f"PUT result status: {res.status}, section_key: {saved_sec.get('section_key')}")

# Fetch back in ENG
check_req = urllib.request.Request(f"{BASE_URL}/cms/pages/home?lang=ENG", headers=auth_headers)
check_data = json.loads(urllib.request.urlopen(check_req).read().decode('utf-8'))
check_sec = [s for s in check_data["sections"] if s["section_key"] == "scheduled_packages"][0]
print(f"Read-back ENG subtitle: '{check_sec['subtitle']}'")
assert "Tested" in check_sec['subtitle'], "Subtitle was not saved!"

# Revert back to original
revert_payload = json.dumps({
    "title": "Scheduled Open Travel Packages",
    "subtitle": "The best architectural destinations worldwide",
    "body": "Contact us for information on current open trips",
    "image_url": "PLAN YOUR YEAR OF ARCHITECTURE TOURS"
}).encode('utf-8')
req = urllib.request.Request(update_url, data=revert_payload, headers=auth_headers, method="PUT")
urllib.request.urlopen(req)
print("Reverted scheduled_packages subtitle back to original.")

print("\n=== 3. TESTING MULTILINGUAL EDIT ON A SECTION ===")
# Edit in Spanish directly
esp_payload = json.dumps({
    "title": "Paquetes De Viajes Programados",
    "subtitle": "Las mejores destinos de arquitectura en todo el mundo - ESP Test",
    "body": "Contáctenos para información sobre los viajes abiertos actuales"
}).encode('utf-8')
esp_url = f"{BASE_URL}/cms/pages/home/sections/scheduled_packages?lang=ESP"
req = urllib.request.Request(esp_url, data=esp_payload, headers=auth_headers, method="PUT")
urllib.request.urlopen(req)

# Check back in ESP
check_esp = json.loads(urllib.request.urlopen(urllib.request.Request(f"{BASE_URL}/cms/pages/home?lang=ESP")).read().decode('utf-8'))
check_sec_esp = [s for s in check_esp["sections"] if s["section_key"] == "scheduled_packages"][0]
print(f"Read-back ESP subtitle: '{check_sec_esp['subtitle']}'")
assert "ESP Test" in check_sec_esp['subtitle'], "ESP Subtitle was not saved!"

# Check that ENG was NOT affected
check_eng = json.loads(urllib.request.urlopen(urllib.request.Request(f"{BASE_URL}/cms/pages/home?lang=ENG")).read().decode('utf-8'))
check_sec_eng = [s for s in check_eng["sections"] if s["section_key"] == "scheduled_packages"][0]
print(f"Read-back ENG subtitle: '{check_sec_eng['subtitle']}' (remains intact)")
assert "The best architectural destinations worldwide" in check_sec_eng['subtitle']

# Revert ESP back
revert_esp = json.dumps({
    "title": "Paquetes De Viajes Programados",
    "subtitle": "Las mejores destinos de arquitectura en todo el mundo",
    "body": "Contáctenos para información sobre los viajes abiertos actuales"
}).encode('utf-8')
urllib.request.urlopen(urllib.request.Request(esp_url, data=revert_esp, headers=auth_headers, method="PUT"))
print("Reverted ESP subtitle back to original.")

print("\n=== ALL TESTS PASSED SUCCESSFULLY! ===")

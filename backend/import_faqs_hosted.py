import json
import urllib.request
import sys

# Hosted Backend Base URL (from A-T-T/.env VITE_TOURS_API_BASE_URL)
HOSTED_BASE_URL = "https://3-111-170-250.sslip.io/tours/api"

FAQS = [
    {
        "question": "What is an architecture tour?",
        "answer": "An architecture tour is a guided visit focused on a city's buildings, urban design, and architectural history, led by a professional local architect."
    },
    {
        "question": "Who leads Artchitectours tours?",
        "answer": "Our tours are led by local architects, urban planners, professors, designers, and other architecture professionals who live and work in the city you are visiting."
    },
    {
        "question": "Who can join an architecture tour?",
        "answer": "Our architecture tours are open to anyone with an interest in architecture, design, urbanism, and the built environment. No professional background or previous knowledge is required."
    },
    {
        "question": "Which cities do you offer architecture tours in?",
        "answer": "We run architecture tours in design-forward cities worldwide with new destinations added regularly. Check our list of destinations for more information."
    },
    {
        "question": "Do you offer scheduled tours?",
        "answer": "No. All our tours are private and customized to each client’s interests, schedule, and level of knowledge. We can tailor the itinerary around specific architects, buildings, neighbourhoods, themes, or architectural periods, creating a unique experience for each group."
    },
    {
        "question": "How do I book an architecture tour?",
        "answer": "Browse our tours page to see current itineraries or contact us directly to plan a custom architecture trip for your group."
    },
    {
        "question": "Why choose an architecture tour?",
        "answer": "An architecture tour offers a different way to discover and understand a city through its buildings, spaces, history, and urban development. Rather than simply visiting landmarks, you gain insight into the ideas, people, and stories behind the places you see."
    }
]

def http_request(url, method="GET", data=None):
    headers = {"Content-Type": "application/json"}
    body = json.dumps(data).encode("utf-8") if data else None
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req) as resp:
        if resp.status == 204:
            return None
        return json.loads(resp.read().decode("utf-8"))

def import_faqs():
    print(f"Connecting to hosted backend API: {HOSTED_BASE_URL} ...")

    # 1. Upsert Section Title
    print("Updating FAQ Section heading...")
    sec_resp = http_request(
        f"{HOSTED_BASE_URL}/cms/pages/home/sections/faq?lang=ENG",
        method="PUT",
        data={"title": "Frequently Asked Questions"}
    )
    print("FAQ Section Heading set:", sec_resp.get("title"))

    # 2. Get existing items under FAQ section and delete them
    page_resp = http_request(f"{HOSTED_BASE_URL}/cms/pages/home?lang=ENG")
    faq_sec = next((s for s in page_resp.get("sections", []) if s.get("section_key") == "faq"), None)
    
    if faq_sec and faq_sec.get("items"):
        print(f"Clearing {len(faq_sec['items'])} old FAQ items...")
        for item in faq_sec["items"]:
            item_id = item["id"]
            try:
                http_request(f"{HOSTED_BASE_URL}/cms/pages/home/sections/faq/items/{item_id}", method="DELETE")
                print(f"Deleted old item #{item_id}")
            except Exception as e:
                print(f"Failed deleting item #{item_id}: {e}")

    # 3. Insert 7 FAQs into hosted API
    print("Importing 7 new FAQs into hosted backend API...")
    for idx, faq in enumerate(FAQS):
        item_resp = http_request(
            f"{HOSTED_BASE_URL}/cms/pages/home/sections/faq/items?lang=ENG",
            method="POST",
            data={
                "title": faq["question"],
                "body": faq["answer"],
                "sort_order": idx
            }
        )
        print(f"  [{idx + 1}/7] Created FAQ #{item_resp.get('id')}: {faq['question']}")

    # 4. Verify
    verify_resp = http_request(f"{HOSTED_BASE_URL}/cms/pages/home?lang=ENG")
    verify_sec = next((s for s in verify_resp.get("sections", []) if s.get("section_key") == "faq"), None)
    items_count = len(verify_sec.get("items", [])) if verify_sec else 0
    print(f"\nSUCCESS! {items_count} FAQs are now live in the hosted backend API and will reflect in both Admin Portal and Frontend Tours Portal.")

if __name__ == "__main__":
    import_faqs()

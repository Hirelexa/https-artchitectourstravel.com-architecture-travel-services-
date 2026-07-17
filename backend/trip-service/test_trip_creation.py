from fastapi.testclient import TestClient
from app.main import app
import os
import json

client = TestClient(app)

# Let's override WETRAVEL_API_KEY environment variable to ensure we test the fallback logic
os.environ["WETRAVEL_API_KEY"] = "MOCK_KEY"

# The endpoint requires admin header
headers = {
    "x-user-roles": "admin"
}

payload = {
    "slug": "test-wetravel-trip-123",
    "destination": "Paris, France",
    "country": "France",
    "image": "https://example.com/paris.jpg",
    "month": "July 2026",
    "dates": "2026-07-01 to 2026-07-10",
    "price": "$2000",
    "status": "Open",
    "intro": "A beautiful trip",
    "participants": "10-15",
    "highlightsTag": "Eiffel Tower",
    "program": [],
    "highlights": [],
    "hotels": [],
    "bookingConditions": [],
    "cancellation": [],
    "included": [],
    "notIncluded": [],
    "addons": []
}

def test_create_trip():
    print("Testing trip creation endpoint...")
    response = client.post("/api/v1/trip/trips", json=payload, headers=headers)
    
    if response.status_code == 201:
        print("Success!")
        data = response.json()
        print(json.dumps(data, indent=2))
        
        # Verify wetravel_uuid is in the response (or at least it didn't crash)
        if data.get("wetravel_uuid"):
             print(f"WeTravel UUID created: {data['wetravel_uuid']}")
        else:
             print("WeTravel UUID is None (expected since we used a mock key and the actual API call fails).")
    else:
        print(f"Failed with status {response.status_code}")
        print(response.text)

if __name__ == "__main__":
    test_create_trip()

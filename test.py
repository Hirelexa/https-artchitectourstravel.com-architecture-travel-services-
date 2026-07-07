import httpx
import uuid
import sys
import os
import time
import subprocess

BASE_URL = "http://127.0.0.1:8000"

# Print formatting helpers
def print_header(title):
    print("\n" + "="*50)
    print(f" {title}")
    print("="*50)

def print_result(api_name, success, info=""):
    status = "PASS" if success else "FAIL"
    marker = "[OK]" if success else "[ERROR]"
    details = f" - {info}" if info else ""
    print(f"[{status}] {marker} {api_name}{details}")

def run_tests():
    print_header("Starting Automated API Verification Test Suite")
    
    # Clean and re-seed the database to ensure a clean slate
    print("Clearing database schemas...")
    try:
        import psycopg2
        from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
        
        pg_user = os.getenv("POSTGRES_USER", "postgres")
        pg_pass = os.getenv("POSTGRES_PASSWORD", "akarsh123")
        pg_host = os.getenv("POSTGRES_HOST", "localhost")
        pg_port = os.getenv("POSTGRES_PORT", "5432")
        pg_db = os.getenv("POSTGRES_DB", "travel_os")
        
        conn = psycopg2.connect(
            user=pg_user,
            password=pg_pass,
            host=pg_host,
            port=pg_port,
            database=pg_db
        )
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        cur = conn.cursor()
        for schema in ["auth", "booking", "catalogue", "crm", "operations", "ai"]:
            cur.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
        cur.close()
        conn.close()
        print("Database cleared successfully.")
    except Exception as e:
        print("Warning: Could not clear database:", e)
        
    print("Running database seeding...")
    try:
        sys.path.insert(0, os.getcwd())
        from backend.seed import run_seeding
        run_seeding()
    except Exception as e:
        print("Error seeding database:", e)
        
    # Store dynamic IDs
    state = {
        "admin_token": None,
        "customer_token": None,
        "guide_token": None,
        "destination_id": None,
        "trip_id": None,
        "departure_id": None,
        "booking_id": None,
        "invoice_id": None,
        "guide_user_id": None,
        "guide_profile_id": None,
        "assignment_id": None,
    }
    
    # --- 1. LOGIN TESTS ---
    print_header("1. Authentication Service Tests")
    
    # Log in as Admin
    try:
        r = httpx.post(f"{BASE_URL}/api/v1/auth/token", json={
            "email": "admin@travelos.com",
            "password": "SecurePassword123"
        })
        if r.status_code == 200:
            state["admin_token"] = r.json()["access_token"]
            print_result("POST /api/v1/auth/token (Admin)", True)
        else:
            print_result("POST /api/v1/auth/token (Admin)", False, f"Status: {r.status_code}")
    except Exception as e:
        print_result("POST /api/v1/auth/token (Admin)", False, str(e))
        
    # Log in as Customer
    try:
        r = httpx.post(f"{BASE_URL}/api/v1/auth/token", json={
            "email": "customer@travelos.com",
            "password": "SecurePassword123"
        })
        if r.status_code == 200:
            state["customer_token"] = r.json()["access_token"]
            print_result("POST /api/v1/auth/token (Customer)", True)
        else:
            print_result("POST /api/v1/auth/token (Customer)", False, f"Status: {r.status_code}")
    except Exception as e:
        print_result("POST /api/v1/auth/token (Customer)", False, str(e))

    # Log in as Guide
    try:
        r = httpx.post(f"{BASE_URL}/api/v1/auth/token", json={
            "email": "guide@travelos.com",
            "password": "SecurePassword123"
        })
        if r.status_code == 200:
            state["guide_token"] = r.json()["access_token"]
            # Fetch guide user ID from JWT payload
            import jwt
            payload = jwt.decode(state["guide_token"], options={"verify_signature": False})
            state["guide_user_id"] = payload.get("sub")
            print_result("POST /api/v1/auth/token (Guide)", True)
        else:
            print_result("POST /api/v1/auth/token (Guide)", False, f"Status: {r.status_code}")
    except Exception as e:
        print_result("POST /api/v1/auth/token (Guide)", False, str(e))

    # Test /me Endpoint (Profile)
    if state["admin_token"]:
        try:
            headers = {"Authorization": f"Bearer {state['admin_token']}"}
            r = httpx.get(f"{BASE_URL}/api/v1/auth/me?token={state['admin_token']}", headers=headers)
            if r.status_code == 200:
                print_result("GET /api/v1/auth/me", True, f"Email: {r.json()['email']}")
            else:
                print_result("GET /api/v1/auth/me", False, f"Status: {r.status_code}")
        except Exception as e:
            print_result("GET /api/v1/auth/me", False, str(e))

    # --- 2. CATALOGUE SERVICE TESTS ---
    print_header("2. Catalogue Service Tests")
    
    # Create Destination (Admin only)
    if state["admin_token"]:
        try:
            headers = {"Authorization": f"Bearer {state['admin_token']}"}
            dest_slug = f"testing-dest-{uuid.uuid4().hex[:4]}"
            r = httpx.post(f"{BASE_URL}/api/v1/catalogue/destinations", json={
                "name": "Testing Destination",
                "slug": dest_slug,
                "country": "TestCountry"
            }, headers=headers)
            if r.status_code == 201:
                state["destination_id"] = r.json()["id"]
                print_result("POST /api/v1/catalogue/destinations", True, f"ID: {state['destination_id']}")
            else:
                print_result("POST /api/v1/catalogue/destinations", False, f"Status: {r.status_code}")
        except Exception as e:
            print_result("POST /api/v1/catalogue/destinations", False, str(e))

    # Get Destinations (Public)
    try:
        r = httpx.get(f"{BASE_URL}/api/v1/catalogue/destinations")
        if r.status_code == 200:
            print_result("GET /api/v1/catalogue/destinations", True, f"Count: {len(r.json())}")
        else:
            print_result("GET /api/v1/catalogue/destinations", False, f"Status: {r.status_code}")
    except Exception as e:
        print_result("GET /api/v1/catalogue/destinations", False, str(e))

    # Create Trip (Admin only)
    if state["admin_token"] and state["destination_id"]:
        try:
            headers = {"Authorization": f"Bearer {state['admin_token']}"}
            trip_slug = f"testing-trip-{uuid.uuid4().hex[:4]}"
            r = httpx.post(f"{BASE_URL}/api/v1/catalogue/trips", json={
                "destination_id": state["destination_id"],
                "title": "Testing Adventure Tour",
                "slug": trip_slug,
                "description": "5 days of tests",
                "duration_days": 5,
                "itinerary": ["Day 1...", "Day 5..."],
                "inclusions": ["TestInclusions"],
                "exclusions": ["TestExclusions"],
                "difficulty_level": "easy"
            }, headers=headers)
            if r.status_code == 201:
                state["trip_id"] = r.json()["id"]
                print_result("POST /api/v1/catalogue/trips", True, f"ID: {state['trip_id']}")
            else:
                print_result("POST /api/v1/catalogue/trips", False, f"Status: {r.status_code} {r.text}")
        except Exception as e:
            print_result("POST /api/v1/catalogue/trips", False, str(e))

    # Create Departure (Admin only)
    if state["admin_token"] and state["trip_id"]:
        try:
            headers = {"Authorization": f"Bearer {state['admin_token']}"}
            r = httpx.post(f"{BASE_URL}/api/v1/catalogue/departures", json={
                "trip_id": state["trip_id"],
                "start_date": "2026-10-01",
                "end_date": "2026-10-06",
                "base_price": 1500.0,
                "deposit_amount": 300.0,
                "max_slots": 10
            }, headers=headers)
            if r.status_code == 201:
                state["departure_id"] = r.json()["id"]
                print_result("POST /api/v1/catalogue/departures", True, f"ID: {state['departure_id']}")
            else:
                print_result("POST /api/v1/catalogue/departures", False, f"Status: {r.status_code} {r.text}")
        except Exception as e:
            print_result("POST /api/v1/catalogue/departures", False, str(e))

    # Check Availability (Public)
    if state["departure_id"]:
        try:
            r = httpx.get(f"{BASE_URL}/api/v1/catalogue/departures/{state['departure_id']}/availability")
            if r.status_code == 200:
                print_result("GET /api/v1/catalogue/departures/{id}/availability", True, f"Slots remaining: {r.json()['remaining_slots']}")
            else:
                print_result("GET /api/v1/catalogue/departures/{id}/availability", False, f"Status: {r.status_code}")
        except Exception as e:
            print_result("GET /api/v1/catalogue/departures/{id}/availability", False, str(e))

    # --- 3. CRM SERVICE TESTS ---
    print_header("3. CRM & Lead Service Tests")
    
    # Create CRM Lead (Public)
    customer_email = f"lead_{uuid.uuid4().hex[:4]}@example.com"
    try:
        r = httpx.post(f"{BASE_URL}/api/v1/crm/leads", json={
            "email": customer_email,
            "first_name": "CRMTest",
            "last_name": "Customer",
            "source": "api_test",
            "interest_description": "Interested in easy tours",
            "estimated_value": 1500.0
        })
        if r.status_code == 201:
            print_result("POST /api/v1/crm/leads", True, f"Email: {customer_email}")
        else:
            print_result("POST /api/v1/crm/leads", False, f"Status: {r.status_code}")
    except Exception as e:
        print_result("POST /api/v1/crm/leads", False, str(e))

    # Create Subscriber (Public)
    try:
        r = httpx.post(f"{BASE_URL}/api/v1/crm/subscribers", json={
            "email": f"subscriber_{uuid.uuid4().hex[:4]}@example.com",
            "first_name": "SubTest",
            "last_name": "User",
            "gdpr_consent": True
        })
        if r.status_code == 201:
            print_result("POST /api/v1/crm/subscribers", True)
        else:
            print_result("POST /api/v1/crm/subscribers", False, f"Status: {r.status_code}")
    except Exception as e:
        print_result("POST /api/v1/crm/subscribers", False, str(e))

    # List CRM Customers (Admin only)
    if state["admin_token"]:
        try:
            headers = {"Authorization": f"Bearer {state['admin_token']}"}
            r = httpx.get(f"{BASE_URL}/api/v1/crm/customers", headers=headers)
            if r.status_code == 200:
                print_result("GET /api/v1/crm/customers", True, f"Count: {len(r.json())}")
            else:
                print_result("GET /api/v1/crm/customers", False, f"Status: {r.status_code}")
        except Exception as e:
            print_result("GET /api/v1/crm/customers", False, str(e))

    # --- 4. BOOKING SERVICE TESTS ---
    print_header("4. Booking & Commerce Service Tests")
    
    # Create Booking
    if state["customer_token"] and state["departure_id"]:
        try:
            headers = {"Authorization": f"Bearer {state['customer_token']}"}
            
            # Fetch crm customer id
            headers_admin = {"Authorization": f"Bearer {state['admin_token']}"}
            cust_list_resp = httpx.get(f"{BASE_URL}/api/v1/crm/customers", headers=headers_admin)
            customer_id = cust_list_resp.json()[0]["id"]
            
            r = httpx.post(f"{BASE_URL}/api/v1/bookings/", json={
                "customer_id": customer_id,
                "departure_id": state["departure_id"],
                "passengers": [
                    {
                        "first_name": "BookingTest",
                        "last_name": "Traveler",
                        "email": "traveler@example.com",
                        "passport_number": "EX998877",
                        "passport_expiry": "2030-01-01",
                        "date_of_birth": "1990-01-01"
                    }
                ],
                "addons": [],
                "currency": "USD"
            }, headers=headers, follow_redirects=True)
            if r.status_code == 201:
                state["booking_id"] = r.json()["id"]
                print_result("POST /api/v1/bookings", True, f"ID: {state['booking_id']}")
            else:
                print_result("POST /api/v1/bookings", False, f"Status: {r.status_code} {r.text}")
        except Exception as e:
            print_result("POST /api/v1/bookings", False, str(e))

    # Get Booking details
    if state["booking_id"] and state["customer_token"]:
        try:
            headers = {"Authorization": f"Bearer {state['customer_token']}"}
            r = httpx.get(f"{BASE_URL}/api/v1/bookings/{state['booking_id']}", headers=headers)
            if r.status_code == 200:
                print_result("GET /api/v1/bookings/{id}", True, f"Total Price: ${r.json()['total_price']}")
            else:
                print_result("GET /api/v1/bookings/{id}", False, f"Status: {r.status_code}")
        except Exception as e:
            print_result("GET /api/v1/bookings/{id}", False, str(e))

    # Create Stripe Checkout Session
    if state["booking_id"] and state["customer_token"]:
        try:
            headers = {"Authorization": f"Bearer {state['customer_token']}"}
            r = httpx.post(f"{BASE_URL}/api/v1/bookings/{state['booking_id']}/payments/stripe-session", headers=headers)
            if r.status_code == 200:
                print_result("POST /api/v1/bookings/{id}/payments/stripe-session", True, f"Session ID: {r.json().get('session_id')}")
            else:
                print_result("POST /api/v1/bookings/{id}/payments/stripe-session", False, f"Status: {r.status_code}")
        except Exception as e:
            print_result("POST /api/v1/bookings/{id}/payments/stripe-session", False, str(e))

    # Simulating Stripe Webhook (Capture Payment)
    if state["booking_id"]:
        try:
            r = httpx.post(f"{BASE_URL}/api/v1/bookings/webhooks/stripe", json={
                "booking_id": state["booking_id"],
                "transaction_id": "test_txn_9988",
                "amount": 1500.0
            })
            if r.status_code == 200:
                state["invoice_id"] = r.json().get("invoice_id")
                print_result("POST /api/v1/bookings/webhooks/stripe (Simulation)", True, f"Invoice ID: {state['invoice_id']}")
            else:
                print_result("POST /api/v1/bookings/webhooks/stripe (Simulation)", False, f"Status: {r.status_code}")
        except Exception as e:
            print_result("POST /api/v1/bookings/webhooks/stripe (Simulation)", False, str(e))

    # Stream Invoice PDF URL
    if state["invoice_id"] and state["customer_token"]:
        try:
            headers = {"Authorization": f"Bearer {state['customer_token']}"}
            r = httpx.get(f"{BASE_URL}/api/v1/invoices/{state['invoice_id']}/pdf", headers=headers)
            if r.status_code == 200:
                print_result("GET /api/v1/invoices/{id}/pdf", True, f"PDF URL: {r.json().get('pdf_url')}")
            else:
                print_result("GET /api/v1/invoices/{id}/pdf", False, f"Status: {r.status_code}")
        except Exception as e:
            print_result("GET /api/v1/invoices/{id}/pdf", False, str(e))

    # --- 5. OPERATIONS & LOGISTICS TESTS ---
    print_header("5. Operations & Logistics Service Tests")
    
    # Create Guide Profile (Admin only)
    if state["admin_token"] and state["guide_user_id"]:
        try:
            headers = {"Authorization": f"Bearer {state['admin_token']}"}
            r = httpx.post(f"{BASE_URL}/api/v1/operations/guides", json={
                "user_id": state["guide_user_id"],
                "first_name": "GuideTest",
                "last_name": "Leader",
                "email": "guide@travelos.com",
                "phone": "+1234567890",
                "bio": "Experienced trekking tour leader"
            }, headers=headers)
            if r.status_code == 201:
                state["guide_profile_id"] = r.json()["id"]
                print_result("POST /api/v1/operations/guides", True, f"Profile ID: {state['guide_profile_id']}")
            else:
                print_result("POST /api/v1/operations/guides", False, f"Status: {r.status_code} {r.text}")
        except Exception as e:
            print_result("POST /api/v1/operations/guides", False, str(e))

    # Dispatch Assignment (Admin only)
    if state["admin_token"] and state["guide_profile_id"] and state["departure_id"]:
        try:
            headers = {"Authorization": f"Bearer {state['admin_token']}"}
            r = httpx.post(f"{BASE_URL}/api/v1/operations/assignments", json={
                "guide_id": state["guide_profile_id"],
                "departure_id": state["departure_id"],
                "notes": "Please guide this trip safely"
            }, headers=headers)
            if r.status_code == 201:
                state["assignment_id"] = r.json()["id"]
                print_result("POST /api/v1/operations/assignments", True, f"ID: {state['assignment_id']}")
            else:
                print_result("POST /api/v1/operations/assignments", False, f"Status: {r.status_code} {r.text}")
        except Exception as e:
            print_result("POST /api/v1/operations/assignments", False, str(e))

    # Retrieve Active Guide Assignments
    if state["guide_token"]:
        try:
            headers = {"Authorization": f"Bearer {state['guide_token']}"}
            r = httpx.get(f"{BASE_URL}/api/v1/operations/assignments/guide", headers=headers)
            if r.status_code == 200:
                print_result("GET /api/v1/operations/assignments/guide", True, f"Count: {len(r.json())}")
            else:
                print_result("GET /api/v1/operations/assignments/guide", False, f"Status: {r.status_code} {r.text}")
        except Exception as e:
            print_result("GET /api/v1/operations/assignments/guide", False, str(e))

    # Respond to Tour Assignment (Accept)
    if state["assignment_id"] and state["guide_token"]:
        try:
            headers = {"Authorization": f"Bearer {state['guide_token']}"}
            r = httpx.post(f"{BASE_URL}/api/v1/operations/assignments/{state['assignment_id']}/respond?accept=true", headers=headers)
            if r.status_code == 200:
                print_result("POST /api/v1/operations/assignments/{id}/respond", True, f"New Status: {r.json()['status']}")
            else:
                print_result("POST /api/v1/operations/assignments/{id}/respond", False, f"Status: {r.status_code}")
        except Exception as e:
            print_result("POST /api/v1/operations/assignments/{id}/respond", False, str(e))

    # --- 6. AI SERVICE TESTS ---
    print_header("6. AI Vector & Search Service Tests")
    
    # Query AI Recommendations Chat
    try:
        session_id = f"sess_{uuid.uuid4().hex[:6]}"
        r = httpx.post(f"{BASE_URL}/api/v1/ai/chat", json={
            "session_id": session_id,
            "message": "Give me a custom Switzerland package recommendation."
        })
        if r.status_code == 200:
            print_result("POST /api/v1/ai/chat", True, f"Response: {r.json()['response'][:40]}...")
        else:
            print_result("POST /api/v1/ai/chat", False, f"Status: {r.status_code}")
    except Exception as e:
        print_result("POST /api/v1/ai/chat", False, str(e))

    # Upload Knowledge Document
    if state["admin_token"]:
        try:
            headers = {"Authorization": f"Bearer {state['admin_token']}"}
            r = httpx.post(f"{BASE_URL}/api/v1/ai/knowledge/upload", json={
                "title": "Swiss Alps Trekking Guide",
                "source_url": "http://swissalps.guide",
                "content": "The Matterhorn and Zermatt regions offer moderate difficulty hikes with glacier views."
            }, headers=headers)
            if r.status_code == 200:
                print_result("POST /api/v1/ai/knowledge/upload", True)
            else:
                print_result("POST /api/v1/ai/knowledge/upload", False, f"Status: {r.status_code}")
        except Exception as e:
            print_result("POST /api/v1/ai/knowledge/upload", False, str(e))

    # Vector / Content Search
    try:
        r = httpx.post(f"{BASE_URL}/api/v1/ai/search", json={
            "query": "Matterhorn"
        })
        if r.status_code == 200:
            print_result("POST /api/v1/ai/search", True, f"Matches found: {len(r.json()['results'])}")
        else:
            print_result("POST /api/v1/ai/search", False, f"Status: {r.status_code}")
    except Exception as e:
        print_result("POST /api/v1/ai/search", False, str(e))

    print_header("API Verification Testing Completed")

if __name__ == "__main__":
    # Start the backend server programmatically in a subprocess
    print("Starting Travel OS API Gateway server programmatically...")
    log_file = open("C:\\Users\\91850\\.gemini\\antigravity\\brain\\81df4fdd-229d-4493-b78c-d6764cfea674\\scratch\\server.log", "w")
    server_process = subprocess.Popen(
        [sys.executable, "main.py"],
        stdout=log_file,
        stderr=log_file,
        cwd=os.getcwd()
    )
    
    # Wait for server to boot
    time.sleep(4)
    
    try:
        run_tests()
    finally:
        # Guarantee the server is stopped
        print("\nStopping programmatic server...")
        server_process.terminate()
        server_process.wait()
        print("Server stopped.")

import sys
import time
import requests

GATEWAY_URL = "http://localhost:8000"

def log_step(name):
    print("\n" + "="*60)
    print(f" STEP: {name}")
    print("="*60)

def main():
    print("Starting Travel OS Backend End-to-End Integration Verification...")

    # Wait for gateway and services to be fully up if run inside Docker environment
    # For local script execution, expect services are running
    
    # -------------------------------------------------------------
    log_step("1. User Registration (POST /api/v1/auth/register)")
    # -------------------------------------------------------------
    reg_url = f"{GATEWAY_URL}/api/v1/auth/register"
    user_email = f"test_traveler_{int(time.time())}@example.com"
    payload = {
        "email": user_email,
        "password": "Password123",
        "first_name": "Akarsh",
        "last_name": "Hirelexa"
    }
    try:
        res = requests.post(reg_url, json=payload)
        print(f"Status: {res.status_code}")
        print(f"Response: {res.json()}")
        assert res.status_code == 201, "Registration failed"
    except Exception as e:
        print(f"Registration request error: {e}")
        sys.exit(1)

    # -------------------------------------------------------------
    log_step("2. User Authentication & JWT Acquisition (POST /api/v1/auth/token)")
    # -------------------------------------------------------------
    token_url = f"{GATEWAY_URL}/api/v1/auth/token"
    login_payload = {
        "email": user_email,
        "password": "Password123"
    }
    try:
        res = requests.post(token_url, json=login_payload)
        print(f"Status: {res.status_code}")
        token_data = res.json()
        print(f"Response Tokens: {token_data}")
        assert res.status_code == 200, "Authentication failed"
        access_token = token_data["access_token"]
    except Exception as e:
        print(f"Token exchange error: {e}")
        sys.exit(1)

    headers = {"Authorization": f"Bearer {access_token}"}

    # -------------------------------------------------------------
    log_step("3. Query Catalogue Destinations (GET /api/v1/catalogue/destinations)")
    # -------------------------------------------------------------
    dest_url = f"{GATEWAY_URL}/api/v1/catalogue/destinations"
    try:
        res = requests.get(dest_url)
        print(f"Status: {res.status_code}")
        destinations = res.json()
        print(f"Destinations found: {destinations}")
        assert res.status_code == 200, "Failed to get destinations"
    except Exception as e:
        print(f"Destinations query error: {e}")
        sys.exit(1)

    # -------------------------------------------------------------
    log_step("4. Query Catalogue Trips (GET /api/v1/catalogue/trips)")
    # -------------------------------------------------------------
    trips_url = f"{GATEWAY_URL}/api/v1/catalogue/trips"
    try:
        res = requests.get(trips_url)
        print(f"Status: {res.status_code}")
        trips = res.json()
        print(f"Trips catalog: {trips}")
        assert res.status_code == 200, "Failed to get trips"
        assert len(trips) > 0, "No trips seeded"
        trip = trips[0]
        departure = trip["departures"][0]
        departure_id = departure["id"]
        customer_id = trip["destination"]["id"] # use destination id as mock customer uuid for demo simplicity
    except Exception as e:
        print(f"Trips query error: {e}")
        sys.exit(1)

    # -------------------------------------------------------------
    log_step("5. Create Booking & Lock Slots (POST /api/v1/bookings)")
    # -------------------------------------------------------------
    booking_url = f"{GATEWAY_URL}/api/v1/bookings"
    booking_payload = {
        "departure_id": departure_id,
        "customer_id": customer_id,
        "passengers": [
            {
                "first_name": "Akarsh",
                "last_name": "Hirelexa",
                "email": user_email,
                "date_of_birth": "1995-05-15",
                "passport_number": "PP1234567",
                "passport_expiry": "2030-10-20",
                "dietary_requirements": "Vegetarian",
                "is_primary_contact": True
            }
        ],
        "addons": []
    }
    try:
        res = requests.post(booking_url, json=booking_payload, headers=headers)
        print(f"Status: {res.status_code}")
        booking_data = res.json()
        print(f"Booking created: {booking_data}")
        assert res.status_code == 201, "Booking creation failed"
        booking_id = booking_data["id"]
    except Exception as e:
        print(f"Booking error: {e}")
        sys.exit(1)

    # -------------------------------------------------------------
    log_step("6. Get Stripe Checkout Session (POST /api/v1/bookings/{id}/payments/stripe-session)")
    # -------------------------------------------------------------
    session_url = f"{GATEWAY_URL}/api/v1/bookings/{booking_id}/payments/stripe-session"
    try:
        res = requests.post(session_url, headers=headers)
        print(f"Status: {res.status_code}")
        session_data = res.json()
        print(f"Checkout Link payload: {session_data}")
        assert res.status_code == 200, "Checkout session acquisition failed"
        session_id = session_data["session_id"]
    except Exception as e:
        print(f"Stripe session fetch error: {e}")
        sys.exit(1)

    # -------------------------------------------------------------
    log_step("7. Mock Stripe Webhook Callback (POST /api/v1/bookings/webhooks/stripe)")
    # -------------------------------------------------------------
    webhook_url = f"{GATEWAY_URL}/api/v1/bookings/webhooks/stripe"
    webhook_payload = {
        "booking_id": booking_id,
        "transaction_id": session_id,
        "amount": booking_data["total_price"]
    }
    try:
        res = requests.post(webhook_url, json=webhook_payload)
        print(f"Status: {res.status_code}")
        webhook_res = res.json()
        print(f"Webhook outcome: {webhook_res}")
        assert res.status_code == 200, "Webhook processing failed"
        invoice_id = webhook_res["invoice_id"]
    except Exception as e:
        print(f"Webhook delivery error: {e}")
        sys.exit(1)

    # -------------------------------------------------------------
    log_step("8. Verify Final Booking Payment Details (GET /api/v1/bookings/{id})")
    # -------------------------------------------------------------
    verify_url = f"{GATEWAY_URL}/api/v1/bookings/{booking_id}"
    try:
        res = requests.get(verify_url, headers=headers)
        print(f"Status: {res.status_code}")
        final_booking = res.json()
        print(f"Final Booking Status: {final_booking['status']}")
        print(f"Amount Paid: ${final_booking['amount_paid']}")
        assert final_booking["status"] == "confirmed", "Booking is not marked confirmed after payment"
        assert final_booking["amount_paid"] == final_booking["total_price"], "Amount paid mismatch"
    except Exception as e:
        print(f"Verification error: {e}")
        sys.exit(1)

    # -------------------------------------------------------------
    log_step("9. Retrieve Final Invoice Link (GET /api/v1/invoices/{id}/pdf)")
    # -------------------------------------------------------------
    invoice_url = f"{GATEWAY_URL}/api/v1/invoices/{invoice_id}/pdf"
    try:
        res = requests.get(invoice_url, headers=headers)
        print(f"Status: {res.status_code}")
        invoice_pdf = res.json()
        print(f"Invoice details: {invoice_pdf}")
        assert res.status_code == 200, "Failed to fetch invoice"
    except Exception as e:
        print(f"Invoice fetch error: {e}")
        sys.exit(1)

    # -------------------------------------------------------------
    log_step("10. Verify AI Smart Recommendation Chat (POST /api/v1/ai/chat)")
    # -------------------------------------------------------------
    ai_chat_url = f"{GATEWAY_URL}/api/v1/ai/chat"
    ai_payload = {
        "session_id": "test_session_12345",
        "message": "Recommend hiking routes in the Swiss Alps"
    }
    try:
        res = requests.post(ai_chat_url, json=ai_payload)
        print(f"Status: {res.status_code}")
        ai_res = res.json()
        print(f"AI response: {ai_res['response']}")
        assert res.status_code == 200, "AI chat failed"
    except Exception as e:
        print(f"AI chat error: {e}")
        sys.exit(1)

    print("\n" + "*"*60)
    print(" ALL API VERIFICATION TESTS PASSED SUCCESSFULLY!")
    print("*"*60)

if __name__ == "__main__":
    main()

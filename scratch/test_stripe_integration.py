import sys
import os
from pathlib import Path

# Add project directory to sys.path
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from dotenv import load_dotenv
load_dotenv(backend_dir / ".env")

def test_stripe_keys():
    pub_key = os.getenv("STRIPE_PUBLISHABLE_KEY")
    sec_key = os.getenv("STRIPE_SECRET_KEY")
    print("Testing Stripe Keys in Environment...")
    assert pub_key == "pk_test_51PrEHfP2HFbEuYg0jBzH6EVrrt23f6XnqNxIuDlE2GgGRowegTbveyqReAvWLiPKCJn0XgQ14EXOpiUSLZBQcrSK00tpfU4UWU", f"Publishable key mismatch: {pub_key}"
    assert sec_key == "sk_test_51PrEHfP2HFbEuYg0ccIu1DjEAJ8A9mcMKoye7nILwyRpqI5xMQY1ecIyVErKVDedHCihZJ4sGORBMICThTfwjKxr008WVio2qs", f"Secret key mismatch: {sec_key}"
    print("[OK] Stripe Keys match user specifications exactly.")

def test_database_and_services():
    from backend.we_travel_service.app.db_config import Base, engine, SessionLocal
    from backend.we_travel_service.app import models, crud, services
    from sqlalchemy import text

    # Ensure schema and tables exist
    with engine.connect() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS we_travel"))
        conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS stripe_payment_intent_id VARCHAR"))
        conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS stripe_checkout_session_id VARCHAR"))
        conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS receipt_url VARCHAR"))
        conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS refund_status VARCHAR DEFAULT 'none'"))
        conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS refunded_amount DOUBLE PRECISION DEFAULT 0.0"))
        conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR"))
        conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS customer_name VARCHAR"))
        conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS customer_email VARCHAR"))
        conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS raw_metadata TEXT"))
        conn.commit()
    Base.metadata.create_all(bind=engine)
    print("[OK] WeTravel database tables initialized successfully.")

    db = SessionLocal()
    try:
        # 1. Verify non-existent booking fails
        print("Testing payment intent creation with non-existent booking...")
        try:
            services.PaymentService.create_stripe_intent(
                db=db,
                booking_id="non-existent-booking-id-12345",
                amount=100.0,
                currency="usd"
            )
            assert False, "Should have raised 404 for non-existent booking!"
        except Exception as e:
            assert getattr(e, "status_code", None) == 404, f"Expected 404, got {e}"
            print("[OK] Payment creation correctly blocked for non-existent booking.")

        # 2. Create sample trip, tour, guest, booking for testing
        print("Creating test booking record...")
        import uuid
        unique_id = uuid.uuid4().hex[:6]
        trip = models.Trip(
            title=f"Stripe Test Trip {unique_id}",
            slug=f"stripe-test-trip-{unique_id}",
            description="Testing Stripe Integration",
            duration_days=7,
            status=models.TripStatus.ACTIVE
        )
        db.add(trip)
        db.commit()
        db.refresh(trip)

        tour = models.Tour(
            trip_id=trip.id,
            available_slots=10,
            booked_slots=0,
            status="scheduled"
        )
        db.add(tour)
        db.commit()
        db.refresh(tour)

        guest = models.User(
            email=f"test.stripe.customer.{unique_id}@example.com",
            hashed_password="hashed_pwd_test",
            full_name="John Stripe Customer",
            role=models.UserRole.CUSTOMER
        )
        db.add(guest)
        db.commit()
        db.refresh(guest)

        booking = models.Booking(
            tour_id=tour.id,
            customer_id=guest.id,
            status=models.BookingStatus.PENDING,
            total_price=500.0,
            deposit_paid=0.0,
            balance_due=500.0,
            notes="Test Booking for Stripe"
        )
        db.add(booking)
        db.commit()
        db.refresh(booking)

        print(f"[OK] Test booking created with ID: {booking.id}")

        # 3. Create Stripe Payment Intent linked to booking
        idempotency_key = f"idempotency_test_key_{unique_id}"
        intent_res = services.PaymentService.create_stripe_intent(
            db=db,
            booking_id=booking.id,
            amount=500.0,
            currency="usd",
            idempotency_key=idempotency_key
        )
        print("[OK] Payment Intent created:", intent_res.get("payment_intent_id"))
        assert "payment_intent_id" in intent_res or "client_secret" in intent_res

        # 4. Test Idempotency duplicate check
        dup_intent_res = services.PaymentService.create_stripe_intent(
            db=db,
            booking_id=booking.id,
            amount=500.0,
            currency="usd",
            idempotency_key=idempotency_key
        )
        assert "Duplicate" in dup_intent_res.get("message", ""), "Idempotency check failed to intercept duplicate"
        print("[OK] Idempotency check verified successfully.")

        # 5. Simulate Webhook for payment_intent.succeeded
        intent_id = intent_res.get("payment_intent_id")
        fake_webhook_payload = {
            "type": "payment_intent.succeeded",
            "data": {
                "object": {
                    "id": intent_id,
                    "metadata": {"booking_id": booking.id},
                    "receipt_url": "https://pay.stripe.com/receipts/acct_test/rcpt_12345",
                    "charges": {"data": [{"receipt_url": "https://pay.stripe.com/receipts/acct_test/rcpt_12345"}]}
                }
            }
        }
        import json
        webhook_res = services.PaymentService.handle_stripe_webhook(
            db=db,
            payload=json.dumps(fake_webhook_payload).encode("utf-8"),
            sig_header=""
        )
        print("[OK] Stripe webhook handled:", webhook_res)

        # Refresh booking & payment from DB
        db.refresh(booking)
        payment_record = crud.PaymentCRUD.get_by_stripe_intent_id(db, intent_id)
        assert payment_record is not None, "Payment record not found"
        assert payment_record.status == "completed", f"Expected completed status, got {payment_record.status}"
        assert booking.status == models.BookingStatus.CONFIRMED, f"Expected booking status CONFIRMED, got {booking.status}"
        assert booking.balance_due == 0.0, f"Expected balance_due 0.0, got {booking.balance_due}"
        print("[OK] Payment status updated to completed & Booking status updated to CONFIRMED.")

        # 6. Simulate Webhook for charge.refunded
        refund_webhook_payload = {
            "type": "charge.refunded",
            "data": {
                "object": {
                    "payment_intent": intent_id,
                    "amount_refunded": 20000, # $200.00
                    "refunded": False
                }
            }
        }
        services.PaymentService.handle_stripe_webhook(
            db=db,
            payload=json.dumps(refund_webhook_payload).encode("utf-8"),
            sig_header=""
        )
        db.refresh(payment_record)
        assert payment_record.refund_status == "partial", f"Expected partial refund status, got {payment_record.refund_status}"
        assert payment_record.refunded_amount == 200.0, f"Expected 200.0 refunded amount, got {payment_record.refunded_amount}"
        print("[OK] Refund webhook handled and partial refund status updated.")

        # 7. Test Admin Portal Submodules Data Aggregation
        payments_list = crud.PaymentCRUD.get_all(db)
        assert len(payments_list) > 0
        print("[OK] Admin Portal Business Payments submodule list retrieved.")

        suppliers = crud.SupplierPaymentCRUD.get_all(db)
        print(f"[OK] Admin Portal Suppliers submodule items retrieved (count: {len(suppliers)}).")

        payout_account = crud.PayoutAccountCRUD.create(db, {
            "user_id": guest.id,
            "account_name": "Test Express Payout Account",
            "account_type": "express",
            "country": "US",
            "currency": "USD"
        })
        print("[OK] Admin Portal Payout Accounts submodule account created:", payout_account.id)

        card = crud.VirtualCardCRUD.create(db, {
            "user_id": guest.id,
            "card_holder_name": "John Stripe Customer",
            "last4": "4242",
            "brand": "Visa",
            "exp_month": 12,
            "exp_year": 2028,
            "spend_limit": 1500.0
        })
        print("[OK] Admin Portal WeTravel Virtual Cards submodule card created:", card.id)

        print("\n==========================================")
        print(" ALL STRIPE INTEGRATION TESTS PASSED SUCCESSFULLY!")
        print("==========================================\n")

    finally:
        db.close()

if __name__ == "__main__":
    test_stripe_keys()
    test_database_and_services()

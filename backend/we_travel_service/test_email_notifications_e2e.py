import os
import sys
from datetime import datetime, date, timedelta, timezone

# Add backend directory to sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from dotenv import load_dotenv
load_dotenv(os.path.join(backend_dir, ".env"))

from backend.we_travel_service.app.db_config import SessionLocal, engine, Base
from backend.we_travel_service.app import models
from backend.we_travel_service.app.services import EmailService
from backend.we_travel_service.app.email_templates import (
    booking_confirmation_email,
    payment_receipt_email,
    payment_reminder_email,
    pre_departure_reminder_email,
)

def run_tests():
    print("=" * 70)
    print("RUNNING AUTOMATIC EMAIL NOTIFICATIONS END-TO-END VERIFICATION")
    print("=" * 70)

    db = SessionLocal()
    try:
        # ─────────────────────────────────────────────────────────────────
        # 1. VERIFY EMAIL TEMPLATES & MULTILINGUAL LOCALIZATION (EN, ES, FR)
        # ─────────────────────────────────────────────────────────────────
        print("\n[1] Testing Email Templates & Multilingual Generation (EN, ES, FR)...")
        
        # 1.1 Booking Confirmation
        for lang in ["en", "es", "fr"]:
            subj, html = booking_confirmation_email(
                customer_name="Jean Dupont",
                trip_name="Architecture trip to Finland",
                destination="Helsinki, Finland",
                departure_date=datetime(2027, 7, 1, 10, 0),
                return_date=datetime(2027, 7, 8, 18, 0),
                duration_days=8,
                travelers=2,
                meeting_point="Helsinki Central Station",
                hero_image="https://example.com/helsinki.jpg",
                booking_id="TEST-BK-001",
                amount_paid=500.0,
                currency="EUR",
                payment_method="card",
                transaction_id="pi_test_123456",
                trip_url="https://artchitectours.com/trips/finland",
                lang=lang,
            )
            assert "Architecture trip to Finland" in html
            assert "500.00" in html
            if lang == "en":
                assert "Booking confirmed" in subj
                assert "Booking Confirmed" in html
            elif lang == "es":
                assert "Reserva confirmada" in subj
                assert "Reserva Confirmada" in html
            elif lang == "fr":
                assert "Réservation confirmée" in subj
                assert "Réservation Confirmée" in html
            print(f"  [OK] Booking confirmation template verified for [{lang.upper()}] - Subject: {subj.encode('ascii', 'replace').decode('ascii')}")

        # 1.2 Payment Receipt
        for lang in ["en", "es", "fr"]:
            subj, html = payment_receipt_email(
                customer_name="Maria Garcia",
                trip_name="Modern Architecture in Paris",
                booking_id="TEST-BK-002",
                amount_paid=1250.0,
                currency="EUR",
                payment_method="paypal",
                transaction_id="PAYPAL-TXN-789",
                pending_balance=0.0,
                paid_at=datetime.now(timezone.utc),
                receipt_url=None,
                trip_url="https://artchitectours.com/trips/paris",
                invoice_url="https://api.artchitectours.com/invoices/TEST-BK-002.pdf",
                lang=lang,
            )
            assert "1,250.00" in html
            assert "PAYPAL-TXN-789" in html
            if lang == "en":
                assert "Payment receipt" in subj
                assert "Thank you for your payment" in html
            elif lang == "es":
                assert "Recibo de pago" in subj
                assert "Muchas gracias por tu pago" in html
            elif lang == "fr":
                assert "Reçu de paiement" in subj
                assert "Nous vous remercions pour votre paiement" in html
            print(f"  [OK] Payment receipt template verified for [{lang.upper()}] - Subject: {subj.encode('ascii', 'replace').decode('ascii')}")

        # 1.3 Payment Reminder (7 days before due)
        due_test_date = datetime.now(timezone.utc) + timedelta(days=7)
        for lang in ["en", "es", "fr"]:
            subj, html = payment_reminder_email(
                customer_name="Alex Smith",
                trip_name="Tokyo Futuristic Design",
                booking_id="TEST-BK-003",
                amount_due=800.0,
                due_date=due_test_date,
                currency="EUR",
                installment_name="Second Installment",
                is_auto_charge=False,
                pending_balance=800.0,
                trip_url="https://artchitectours.com/trips/tokyo",
                lang=lang,
            )
            assert "800.00" in html
            if lang == "en":
                assert "Payment reminder" in subj
                assert "friendly reminder" in html
            elif lang == "es":
                assert "Recordatorio de pago" in subj
                assert "Te recordamos" in html
            elif lang == "fr":
                assert "Rappel de paiement" in subj
                assert "rappelons" in html
            print(f"  [OK] Payment reminder template verified for [{lang.upper()}] - Subject: {subj.encode('ascii', 'replace').decode('ascii')}")

        # 1.4 Pre-Departure Reminder (Exact user copy check)
        dep_test_date = datetime.now(timezone.utc) + timedelta(days=7)
        for lang in ["en", "es", "fr"]:
            subj, html = pre_departure_reminder_email(
                customer_name="Traveler Group",
                trip_name="Finland Architecture Tour",
                departure_date=dep_test_date,
                destination="Finland",
                booking_id="TEST-BK-004",
                trip_url="https://artchitectours.com/trips/finland",
                lang=lang,
            )
            # Verify required emojis and key blocks
            assert "🌍✈️" in html
            assert "🧳" in html
            assert "📱" in html
            assert "WhatsApp" in html
            assert "Artchitectours" in html

            if lang == "en":
                assert "Hello everyone! 🌍✈️" in html
                assert "Our adventure is just one week away!" in html
                assert "Don’t forget your passport!" in html
                assert "Online information meeting" in html
                assert "Warm regards" in html
            elif lang == "es":
                assert "¡Hola a todos! 🌍✈️" in html
                assert "¡Nuestra aventura está a solo una semana!" in html
                assert "pasaporte" in html
                assert "Reunión informativa online" in html
                assert "Un cordial saludo" in html
            elif lang == "fr":
                assert "Bonjour à tous ! 🌍✈️" in html
                assert "Notre aventure n'est plus qu'à une semaine !" in html
                assert "N'oubliez pas votre passeport !" in html
                assert "Réunion d'information en ligne" in html
                assert "chaleureusement" in html
            print(f"  [OK] Pre-departure reminder template verified for [{lang.upper()}] - Subject: {subj.encode('ascii', 'replace').decode('ascii')}")

        # ─────────────────────────────────────────────────────────────────
        # 2. TEST DEDUPLICATION LEDGER IN DATABASE
        # ─────────────────────────────────────────────────────────────────
        print("\n[2] Testing Deduplication Ledger (BookingNotification table)...")
        test_booking_id = f"test-dedup-{int(datetime.now().timestamp())}"
        test_email = "test-participant@example.com"
        test_ref = "2027-07-01"

        # Initially should not have been sent
        assert not EmailService.has_notification_been_sent(
            db, test_booking_id, "departure_reminder_7d", test_email, test_ref
        )
        print("  [OK] Initial notification check returns False (not sent yet)")

        # Record sending
        EmailService.record_notification(
            db, test_booking_id, "regular", "departure_reminder_7d", test_email, test_ref, "en", status="sent"
        )
        db.commit()

        # Now should report sent
        assert EmailService.has_notification_been_sent(
            db, test_booking_id, "departure_reminder_7d", test_email, test_ref
        )
        print("  [OK] After recording send, deduplication check returns True (prevents double sending)")

        # Clean up test row
        db.query(models.BookingNotification).filter(
            models.BookingNotification.booking_id == test_booking_id
        ).delete()
        db.commit()
        print("  [OK] Cleaned up test ledger record")

        # ─────────────────────────────────────────────────────────────────
        # 3. TEST 7-DAY PRE-DEPARTURE SWEEP LOGIC WITH CONFIRMED / CANCELLED TRIPS
        # ─────────────────────────────────────────────────────────────────
        print("\n[3] Testing Scheduled Pre-Departure Reminder Trigger Logic...")
        # Target departure date is exactly 7 days from today
        target_dep = date.today() + timedelta(days=7)
        not_target_dep = date.today() + timedelta(days=14)

        # Create dummy trip, destination, tour, customer, and booking
        trip_id = f"test-trip-{int(datetime.now().timestamp())}"
        tour_id_7d = f"test-tour-7d-{int(datetime.now().timestamp())}"
        tour_id_14d = f"test-tour-14d-{int(datetime.now().timestamp())}"
        cust_id = f"test-cust-{int(datetime.now().timestamp())}"
        bk_confirmed_id = f"test-bk-conf-{int(datetime.now().timestamp())}"
        bk_cancelled_id = f"test-bk-canc-{int(datetime.now().timestamp())}"

        trip = models.Trip(
            id=trip_id,
            title="Finnish Modernism Exploration",
            slug=f"finland-test-{int(datetime.now().timestamp())}",
            destination="Helsinki, Finland",
            status=models.TripStatus.ACTIVE,
        )
        db.add(trip)
        db.flush()

        tour_7d = models.Tour(
            id=tour_id_7d,
            trip_id=trip_id,
            departure_date=datetime.combine(target_dep, datetime.min.time()),
            return_date=datetime.combine(target_dep + timedelta(days=7), datetime.min.time()),
            status="scheduled",
        )
        tour_14d = models.Tour(
            id=tour_id_14d,
            trip_id=trip_id,
            departure_date=datetime.combine(not_target_dep, datetime.min.time()),
            return_date=datetime.combine(not_target_dep + timedelta(days=7), datetime.min.time()),
            status="scheduled",
        )
        db.add_all([tour_7d, tour_14d])

        lead_email = f"confirmed-lead-{int(datetime.now().timestamp())}@example.com"
        part_email = f"elena-{int(datetime.now().timestamp())}@example.com"

        cust = models.User(
            id=cust_id,
            email=lead_email,
            full_name="Lead Customer",
            role=models.UserRole.CUSTOMER,
        )
        db.add(cust)
        db.flush()

        # Confirmed booking on 7-day tour with participants
        bk_confirmed = models.Booking(
            id=bk_confirmed_id,
            tour_id=tour_id_7d,
            customer_id=cust_id,
            status=models.BookingStatus.CONFIRMED,
            source_language="es",
            total_price=1200.0,
            deposit_paid=1200.0,
            balance_due=0.0,
        )
        # Cancelled booking on 7-day tour (MUST NOT RECEIVE EMAIL)
        bk_cancelled = models.Booking(
            id=bk_cancelled_id,
            tour_id=tour_id_7d,
            customer_id=cust_id,
            status=models.BookingStatus.CANCELLED,
            source_language="en",
            total_price=1200.0,
        )
        db.add_all([bk_confirmed, bk_cancelled])
        db.flush()

        p1 = models.BookingParticipant(
            id=f"part-1-{int(datetime.now().timestamp())}",
            booking_id=bk_confirmed_id,
            first_name="Elena",
            last_name="Rostova",
            email=part_email,
        )
        db.add(p1)
        db.commit()

        # Sweep with mock email send or actual send_departure_reminders
        # We can test send_departure_reminders with target_days=7
        # Note: EmailService._send will use direct SMTP if credentials valid or log
        res = EmailService.send_departure_reminders(db, target_days=7)
        print(f"  [OK] send_departure_reminders executed: {res}")
        assert res["target_days"] == 7
        assert res["trips_processed"] >= 1

        # Check that confirmed participants were recorded in BookingNotification ledger
        records_conf = db.query(models.BookingNotification).filter(
            models.BookingNotification.booking_id == bk_confirmed_id,
            models.BookingNotification.notification_type == "departure_reminder_7d"
        ).all()
        print(f"  [OK] Confirmed booking generated {len(records_conf)} pre-departure notifications")
        assert len(records_conf) >= 1
        assert any(r.recipient_email == lead_email for r in records_conf)
        assert any(r.recipient_email == part_email for r in records_conf)

        # Check that CANCELLED booking got ZERO reminder emails
        records_canc = db.query(models.BookingNotification).filter(
            models.BookingNotification.booking_id == bk_cancelled_id
        ).all()
        print(f"  [OK] Cancelled booking generated {len(records_canc)} notifications (correct: 0)")
        assert len(records_canc) == 0

        # Check that re-running sweep immediately sends 0 duplicates
        res2 = EmailService.send_departure_reminders(db, target_days=7)
        records_conf_after = db.query(models.BookingNotification).filter(
            models.BookingNotification.booking_id == bk_confirmed_id,
            models.BookingNotification.notification_type == "departure_reminder_7d"
        ).all()
        assert len(records_conf_after) == len(records_conf)
        print("  [OK] Second sweep executed cleanly without duplicate notifications")

        # ─────────────────────────────────────────────────────────────────
        # 4. TEST MAKE YOUR OWN TRIP (MOT) PRE-DEPARTURE & PAYMENT REMINDERS
        # ─────────────────────────────────────────────────────────────────
        print("\n[4] Testing MOT 7-Day Pre-Departure & Payment Reminders...")
        mot_cfg = models.MOTTripConfig(
            id=f"mot-cfg-{int(datetime.now().timestamp())}",
            slug=f"mot-slug-{int(datetime.now().timestamp())}",
            title="Custom Villa Alvar Aalto Journey",
            destination="Noormarkku, Finland",
            status="PUBLISHED",
        )
        db.add(mot_cfg)
        db.flush()

        mot_bk_id = f"mot-bk-{int(datetime.now().timestamp())}"
        mot_email = f"claire-{int(datetime.now().timestamp())}@example.com"
        mot_bk = models.MOTBooking(
            id=mot_bk_id,
            reference=f"MOT-{int(datetime.now().timestamp())}",
            config_id=mot_cfg.id,
            customer_name="Claire Dubois",
            customer_email=mot_email,
            start_date=datetime.combine(target_dep, datetime.min.time()),
            end_date=datetime.combine(target_dep + timedelta(days=5), datetime.min.time()),
            status=models.MOTBookingStatus.FULLY_PAID,
            source_language="fr",
            num_pax=1,
            grand_total=1800.0,
            paid_amount=1800.0,
            pending_balance=0.0,
        )
        db.add(mot_bk)
        db.flush()

        # MOT schedule row due in 7 days
        sched_id = f"sched-{int(datetime.now().timestamp())}"
        sched = models.MOTPaymentSchedule(
            id=sched_id,
            mot_booking_id=mot_bk_id,
            name="Final Payment",
            due_date=target_dep,
            amount=500.0,
            currency="EUR",
            status=models.MOTScheduleStatus.PENDING,
        )
        db.add(sched)
        db.commit()

        # Test MOT departure reminder
        mot_res = EmailService.send_departure_reminders(db, target_days=7)
        mot_records = db.query(models.BookingNotification).filter(
            models.BookingNotification.booking_id == mot_bk_id,
            models.BookingNotification.notification_type == "departure_reminder_7d"
        ).all()
        assert len(mot_records) >= 1
        assert mot_records[0].language == "fr"
        print(f"  [OK] MOT pre-departure reminder sent in FR to {mot_records[0].recipient_email}")

        # Test MOT payment reminder
        pay_res = EmailService.send_payment_reminders(db, lookahead_days=7)
        sched_records = db.query(models.BookingNotification).filter(
            models.BookingNotification.booking_id == mot_bk_id,
            models.BookingNotification.notification_type == "payment_reminder"
        ).all()
        assert len(sched_records) >= 1
        assert sched_records[0].language == "fr"
        print(f"  [OK] MOT payment reminder sent in FR for schedule row {sched_id}")

        # Clean up test entities
        db.query(models.BookingNotification).filter(
            models.BookingNotification.booking_id.in_([bk_confirmed_id, bk_cancelled_id, mot_bk_id])
        ).delete()
        db.query(models.MOTPaymentSchedule).filter(models.MOTPaymentSchedule.id == sched_id).delete()
        db.query(models.MOTBooking).filter(models.MOTBooking.id == mot_bk_id).delete()
        db.query(models.MOTTripConfig).filter(models.MOTTripConfig.id == mot_cfg.id).delete()
        db.query(models.BookingParticipant).filter(models.BookingParticipant.id == p1.id).delete()
        db.query(models.Booking).filter(models.Booking.id.in_([bk_confirmed_id, bk_cancelled_id])).delete()
        db.query(models.Tour).filter(models.Tour.id.in_([tour_id_7d, tour_id_14d])).delete()
        db.query(models.Trip).filter(models.Trip.id == trip_id).delete()
        db.query(models.User).filter(models.User.id == cust_id).delete()
        db.commit()
        print("  [OK] Cleaned up all test database rows")

        print("\n" + "=" * 70)
        print("ALL TESTS PASSED SUCCESSFULLY! 100% VERIFIED.")
        print("=" * 70)

    finally:
        db.close()

if __name__ == "__main__":
    run_tests()

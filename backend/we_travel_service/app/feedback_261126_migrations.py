"""Idempotent schema changes + backfills for client feedback 26/11 (Phase 0
data model). Called at startup from BOTH we_travel_service/app/app.py (service
run on its own) and the root main.py lifespan (sub-app lifespans never run
when mounted), always AFTER Base.metadata.create_all.

Every statement runs in its own transaction (same reason as mot_migrations.py:
one failure must not roll back the rest). All backfills only touch rows whose
new column is still NULL, so re-running them is a no-op.
"""
from sqlalchemy import text

FEEDBACK_261126_DDL = [
    # Per-user admin UI preferences (dashboard widgets, contacts columns, ...)
    "ALTER TABLE we_travel.users ADD COLUMN IF NOT EXISTS preferences JSONB DEFAULT '{}'::jsonb",
    # Payment ledger: when the money was received + payment-link reference
    "ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS paid_at TIMESTAMPTZ",
    "ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS payment_link_id VARCHAR",
    "CREATE INDEX IF NOT EXISTS ix_we_travel_payments_payment_link_id ON we_travel.payments (payment_link_id)",
    "CREATE INDEX IF NOT EXISTS ix_we_travel_payments_paid_at ON we_travel.payments (paid_at)",
    "ALTER TABLE we_travel.payment_links ADD COLUMN IF NOT EXISTS booking_id VARCHAR",
    "CREATE INDEX IF NOT EXISTS ix_we_travel_payment_links_booking_id ON we_travel.payment_links (booking_id)",
    # Bookings: balance due date + traveller count
    "ALTER TABLE we_travel.bookings ADD COLUMN IF NOT EXISTS balance_due_date DATE",
    "ALTER TABLE we_travel.bookings ADD COLUMN IF NOT EXISTS pax_count INTEGER",
    # Payment methods administration (bank details columns already exist)
    "ALTER TABLE we_travel.company_settings ADD COLUMN IF NOT EXISTS paypal_enabled BOOLEAN DEFAULT TRUE",
    "ALTER TABLE we_travel.company_settings ADD COLUMN IF NOT EXISTS stripe_enabled BOOLEAN DEFAULT TRUE",
    "ALTER TABLE we_travel.company_settings ADD COLUMN IF NOT EXISTS openbanking_enabled BOOLEAN DEFAULT TRUE",
    "ALTER TABLE we_travel.company_settings ADD COLUMN IF NOT EXISTS bank_transfer_enabled BOOLEAN DEFAULT TRUE",
    "ALTER TABLE we_travel.company_settings ADD COLUMN IF NOT EXISTS bank_transfer_instructions TEXT",
]

FEEDBACK_261126_BACKFILLS = [
    # Payments made through a payment link: link reference + the link's paid_at.
    """
    UPDATE we_travel.payments p
    SET payment_link_id = COALESCE(p.payment_link_id, l.id),
        paid_at = COALESCE(p.paid_at, l.paid_at)
    FROM we_travel.payment_links l
    WHERE l.payment_id = p.id
      AND (p.payment_link_id IS NULL OR (p.paid_at IS NULL AND l.paid_at IS NOT NULL))
    """,
    # Every other already-paid payment: payments has no updated_at column, so
    # created_at is the best record of when it was paid.
    """
    UPDATE we_travel.payments
    SET paid_at = created_at
    WHERE paid_at IS NULL
      AND status IN ('completed', 'partially_refunded', 'refunded', 'partial')
    """,
    # pax_count from public bookings' notes ("Public site booking · <phone> · N traveler(s)")
    r"""
    UPDATE we_travel.bookings
    SET pax_count = CAST(substring(notes from '(\d+)\s*traveler') AS INTEGER)
    WHERE pax_count IS NULL
      AND notes ~ '^Public site booking'
      AND notes ~ '\d+\s*traveler'
    """,
    # ...else from the participants recorded on the booking. Bookings with
    # neither stay NULL (unknown) rather than getting an invented number.
    """
    UPDATE we_travel.bookings b
    SET pax_count = sub.n
    FROM (
        SELECT booking_id, COUNT(*) AS n
        FROM we_travel.booking_participants
        WHERE booking_id IS NOT NULL
        GROUP BY booking_id
    ) sub
    WHERE sub.booking_id = b.id AND b.pax_count IS NULL
    """,
]

# balance_due_date = departure (tour, else trip start) − N days, never before
# the booking date. N = Site settings booking.balanceDueDays (default 30).
_BALANCE_DUE_BACKFILL = """
    UPDATE we_travel.bookings b
    SET balance_due_date = GREATEST(
        CAST(COALESCE(t.departure_date, tr.start_date) AS DATE) - CAST(:days AS INTEGER),
        CAST(b.created_at AS DATE)
    )
    FROM we_travel.tours t
    LEFT JOIN we_travel.trips tr ON tr.id = t.trip_id
    WHERE b.tour_id = t.id
      AND b.balance_due_date IS NULL
      AND COALESCE(t.departure_date, tr.start_date) IS NOT NULL
"""


def run_feedback_261126_migrations(engine) -> None:
    for stmt in FEEDBACK_261126_DDL + FEEDBACK_261126_BACKFILLS:
        try:
            with engine.begin() as conn:
                conn.execute(text(stmt))
        except Exception as exc:  # noqa: BLE001
            print(f"[Warning] Feedback 26/11 migration step skipped: {exc}")

    try:
        from .site_settings import balance_due_days

        days = balance_due_days(None)
    except Exception:  # noqa: BLE001
        days = 30
    try:
        with engine.begin() as conn:
            conn.execute(text(_BALANCE_DUE_BACKFILL), {"days": int(days)})
    except Exception as exc:  # noqa: BLE001
        print(f"[Warning] Feedback 26/11 balance_due_date backfill skipped: {exc}")

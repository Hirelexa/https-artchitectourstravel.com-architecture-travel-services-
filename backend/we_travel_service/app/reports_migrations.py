"""Idempotent DDL for the unified Reports (client feedback 26/11, R2).

`we_travel.refunds` had no timestamp, so the Transactions report could only
date a refund with its payment's date. This adds `refunds.created_at`:

* the column is added WITHOUT a default first, so existing refunds keep NULL
  (their real date is unknown and must not be invented as "migration time");
* the default `now()` is set afterwards, so every refund inserted from now on
  gets its creation time from the database (the SQLAlchemy model does not need
  the column: inserts that leave it out get the server default).

It also indexes the foreign keys the report queries look rows up by
(payments.booking_id, booking_participants.booking_id, refunds.payment_id).

Called at startup from BOTH we_travel_service/app/app.py and the root main.py
lifespan, after Base.metadata.create_all. Each statement runs in its own
transaction; re-running is a no-op.
"""
from sqlalchemy import text

REPORTS_DDL = [
    "ALTER TABLE we_travel.refunds ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ",
    "ALTER TABLE we_travel.refunds ALTER COLUMN created_at SET DEFAULT now()",
    # The report queries look payments / participants / refunds up per booking
    # or payment; these foreign keys had no index.
    "CREATE INDEX IF NOT EXISTS ix_we_travel_payments_booking_id ON we_travel.payments (booking_id)",
    "CREATE INDEX IF NOT EXISTS ix_we_travel_booking_participants_booking_id ON we_travel.booking_participants (booking_id)",
    "CREATE INDEX IF NOT EXISTS ix_we_travel_refunds_payment_id ON we_travel.refunds (payment_id)",
]


def run_reports_migrations(engine) -> None:
    for stmt in REPORTS_DDL:
        try:
            with engine.begin() as conn:
                conn.execute(text(stmt))
        except Exception as exc:  # noqa: BLE001
            print(f"[Warning] Reports migration step skipped: {exc}")

"""Dry-run report for the unique constraints of client feedback 1.6 (02/12):
"Create a unique, complete database ... Unique fields."

READ-ONLY. It never writes: the connection is opened with
default_transaction_read_only=on, and only SELECTs are run. From the repo root
on the server (same .env as the API):

    python backend/we_travel_service/scripts/report_duplicates_021226.py
    python backend/we_travel_service/scripts/report_duplicates_021226.py --samples 50
    python backend/we_travel_service/scripts/report_duplicates_021226.py --show-emails   # unmasked keys

For every constraint the startup migration (unique_constraints_021226.py)
plans it prints one of:

    present        already enforced by the database
    WOULD CREATE   the data is clean: the next API start creates it
    SKIPPED        rows violate it: duplicate groups / NULL rows are listed with
                   their ids so they can be merged by hand (then restart)
    missing table / column   (that part of the schema doesn't exist here)

followed by ADVISORY checks: duplicates and orphans that are reported only,
because the rule is a business decision (see DATABASE_AUDIT.md).

Emails in duplicate keys are masked (an***@example.com) unless --show-emails.
Exit code: 0 = nothing violates a planned rule, 1 = at least one SKIPPED.
"""
import argparse
import os
import re
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, REPO_ROOT)

_EMAIL = re.compile(r"([A-Za-z0-9._%+-]{1,2})[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+)")

# (label, SQL returning (count, detail)) — read-only, reported only.
ADVISORY = [
    ("Passport registrations repeated per email (trip.inquiries)",
     "SELECT count(*), coalesce(sum(n), 0) FROM (SELECT lower(btrim(email)), count(*) n FROM trip.inquiries "
     "WHERE lower(inquiry_type) LIKE '%passport%' GROUP BY 1 HAVING count(*) > 1) d"),
    ("Website customer accounts with the same email ignoring case (auth.users)",
     "SELECT count(*), coalesce(sum(n), 0) FROM (SELECT lower(btrim(email)), count(*) n FROM auth.users "
     "GROUP BY 1 HAVING count(*) > 1) d"),
    ("Website accounts (auth.users) with no we_travel.users row of the same email",
     "SELECT count(*), count(*) FROM auth.users a WHERE NOT EXISTS (SELECT 1 FROM we_travel.users u "
     "WHERE lower(btrim(u.email)) = lower(btrim(a.email)))"),
    ("Payments sharing a provider_ref (we_travel.payments)",
     "SELECT count(*), coalesce(sum(n), 0) FROM (SELECT provider_ref, count(*) n FROM we_travel.payments "
     "WHERE provider_ref IS NOT NULL AND provider_ref <> '' GROUP BY 1 HAVING count(*) > 1) d"),
    ("Payments sharing a stripe_payment_intent_id (we_travel.payments)",
     "SELECT count(*), coalesce(sum(n), 0) FROM (SELECT stripe_payment_intent_id, count(*) n FROM we_travel.payments "
     "WHERE stripe_payment_intent_id IS NOT NULL GROUP BY 1 HAVING count(*) > 1) d"),
    ("Payment links sharing a paypal_order_id (we_travel.payment_links)",
     "SELECT count(*), coalesce(sum(n), 0) FROM (SELECT paypal_order_id, count(*) n FROM we_travel.payment_links "
     "WHERE paypal_order_id IS NOT NULL GROUP BY 1 HAVING count(*) > 1) d"),
    ("Destinations with the same name and type (we_travel.destinations)",
     "SELECT count(*), coalesce(sum(n), 0) FROM (SELECT lower(btrim(name)), destination_type, count(*) n "
     "FROM we_travel.destinations WHERE name IS NOT NULL GROUP BY 1, 2 HAVING count(*) > 1) d"),
    ("Trips without a Trip ID (we_travel.trips.trip_ref IS NULL)",
     "SELECT count(*), count(*) FROM we_travel.trips WHERE trip_ref IS NULL OR btrim(trip_ref) = ''"),
    ("CRM contacts without an email (we_travel.contacts)",
     "SELECT count(*), count(*) FROM we_travel.contacts WHERE email IS NULL OR btrim(email) = ''"),
    ("Orphan travellers: booking_participants.booking_id not in bookings",
     "SELECT count(*), count(*) FROM we_travel.booking_participants p WHERE p.booking_id IS NOT NULL "
     "AND NOT EXISTS (SELECT 1 FROM we_travel.bookings b WHERE b.id = p.booking_id)"),
    ("Bookings whose package_id no longer exists (no FK in production)",
     "SELECT count(*), count(*) FROM we_travel.bookings b WHERE b.package_id IS NOT NULL "
     "AND NOT EXISTS (SELECT 1 FROM we_travel.trip_packages p WHERE p.id = b.package_id)"),
    ("Bookings whose discount_id no longer exists (no FK in production)",
     "SELECT count(*), count(*) FROM we_travel.bookings b WHERE b.discount_id IS NOT NULL "
     "AND NOT EXISTS (SELECT 1 FROM we_travel.discounts d WHERE d.id = b.discount_id)"),
    ("Enquiries linked to a deleted marketing contact (trip.inquiries.brevo_contact_id)",
     "SELECT count(*), count(*) FROM trip.inquiries i WHERE i.brevo_contact_id IS NOT NULL "
     "AND NOT EXISTS (SELECT 1 FROM brevo.contacts c WHERE c.id = i.brevo_contact_id)"),
    ("Payment links pointing at a missing booking (payment_links.booking_id, soft link)",
     "SELECT count(*), count(*) FROM we_travel.payment_links l WHERE l.booking_id IS NOT NULL "
     "AND NOT EXISTS (SELECT 1 FROM we_travel.bookings b WHERE b.id = l.booking_id)"),
    ("Marketing contacts not linked to a CRM contact (brevo.contacts.we_travel_contact_id IS NULL)",
     "SELECT count(*), count(*) FROM brevo.contacts WHERE we_travel_contact_id IS NULL"),
]


def _mask(value: str, show: bool) -> str:
    if show:
        return value
    return _EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", value)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--samples", type=int, default=20, help="duplicate groups listed per rule (default 20)")
    parser.add_argument("--show-emails", action="store_true", help="print duplicate emails unmasked")
    parser.add_argument("--database-url", help="override DATABASE_URL (otherwise the API's settings)")
    args = parser.parse_args(argv)

    from dotenv import load_dotenv

    load_dotenv(os.path.join(REPO_ROOT, ".env"))
    from sqlalchemy import create_engine, text

    if args.database_url:
        url = args.database_url
    else:
        from backend.we_travel_service.app.db_config import DATABASE_URL as url
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    engine = create_engine(url, connect_args={"options": "-c default_transaction_read_only=on"})

    from backend.we_travel_service.app import unique_constraints_021226 as uq

    statuses = uq.inspect_all(engine, samples=args.samples)
    names = {"present": "present", "clean": "WOULD CREATE", "violations": "SKIPPED",
             "missing_table": "missing table", "missing_column": "missing column", "failed": "CHECK FAILED"}
    skipped = 0
    print("=" * 100)
    print("Planned constraints (unique_constraints_021226.py) - read-only check")
    print("=" * 100)
    for st in statuses:
        c = st.constraint
        state = names.get(st.state, st.state)
        print(f"[{state:>13}] {c.label}")
        reason = getattr(c, "reason", "")
        if reason and st.state != "present":
            print(f"                {reason}")
        if st.state == "violations":
            skipped += 1
            what = "row(s) with NULL" if isinstance(c, uq.NotNull) else f"duplicate group(s), {st.rows} rows"
            print(f"                {st.groups} {what}")
            for dup_key, n, ids in st.samples:
                print(f"                  x{n}  key={_mask(str(dup_key), args.show_emails)!r}  ids={ids}")
        if st.detail:
            print(f"                {st.detail}")

    print()
    print("=" * 100)
    print("Advisory (reported only - business decision, see DATABASE_AUDIT.md)")
    print("=" * 100)
    for label, sql in ADVISORY:
        try:
            with engine.connect() as conn:
                groups, rows = conn.execute(text(sql)).fetchone()
            print(f"  {int(groups or 0):>6} group(s) / {int(rows or 0):>6} row(s)  {label}")
        except Exception as exc:  # noqa: BLE001 - a missing table is not an error here
            print(f"  {'n/a':>6}                       {label}  ({(str(exc).splitlines() or ['?'])[0][:90]})")

    print()
    counts = {}
    for st in statuses:
        counts[names.get(st.state, st.state)] = counts.get(names.get(st.state, st.state), 0) + 1
    print("Summary:", ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    return 1 if skipped else 0


if __name__ == "__main__":
    sys.exit(main())

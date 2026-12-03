"""Unique constraints 02/12 — client feedback 1.6: "Create a unique, complete
database. Forms must comply with the database. Unique fields."

What this adds (all idempotent, schema-qualified, one transaction per
statement, run at startup from the root main.py lifespan — the one production
runs — and from we_travel_service/app/app.py, always AFTER every create_all):

1. Identity / reference uniqueness the application already assumes but the
   database did not enforce (``PLANNED_UNIQUE``). Emails are compared
   case-insensitively through an expression index on ``lower(btrim(email))``
   — stored emails are never rewritten.

   * one Architecture Trips Club application per email (partial index on
     trip.inquiries; every other inquiry type may repeat freely)
   * one newsletter subscription per email (trip.newsletter_subscriptions)
   * Trip ID (we_travel.trips.trip_ref) unique ignoring case/blanks, the rule
     the admin API has enforced since 25/11
   * one Admin/customer account per email (we_travel.users)
   * one CRM contact per email (we_travel.contacts) and one marketing contact
     per email (brevo.contacts)
   * one discount code ignoring case (we_travel.discounts.code)
   * provider idempotency keys (we_travel.payments.idempotency_key) and
     Make-Your-Own-Trip booking references (we_travel.mot_bookings.reference)

2. Model drift (``model_unique_sets``): every UNIQUE the SQLAlchemy models
   declare for the trip / we_travel / tours / brevo schemas must exist in the
   database. ``create_all`` never alters an existing table, so a column that
   was added later with ``ALTER TABLE ... ADD COLUMN`` (trips.slug,
   contacts.crm_contact_id, ...) has no unique index in production even though
   the model says ``unique=True``.

3. NOT NULL where every writer already sets the value (``PLANNED_NOT_NULL``).

Safety rules (client: "preserve all production data, never drop/recreate"):

* Before every CREATE UNIQUE INDEX / SET NOT NULL the live data is checked
  (duplicates / NULLs). When the data violates the rule the step is SKIPPED
  with a warning naming the rule and the number of offending groups. No row
  is ever deleted or modified here. ``scripts/report_duplicates_021226.py``
  prints the same checks read-only (with the offending row ids) so the
  duplicates can be merged by hand; the next restart then creates the index.
* ``CREATE UNIQUE INDEX`` is not run CONCURRENTLY: CONCURRENTLY cannot run
  inside a transaction (every step here runs in its own ``engine.begin()``),
  and a failed concurrent build leaves an INVALID index behind that
  ``IF NOT EXISTS`` would then treat as present — the constraint would
  silently never exist. The tables are small (hundreds to a few thousand
  rows), so a plain build takes milliseconds. ``lock_timeout`` keeps a busy
  table from stalling startup: the step is skipped and retried next start.
* If rows that break a rule are inserted between the check and the CREATE,
  PostgreSQL itself refuses to build the index; the error is logged and
  nothing else happens.

The application checks that go with these indexes (409 instead of a 500 on
an IntegrityError race) live next to the code that writes each table:
trip-service create_inquiry / update_inquiry / newsletter, we_travel
UserCRUD.get_by_email, ContactCRUD.create/update, DiscountCRUD.get_by_code,
TripCRUD.trip_ref_owner, brevo identity.resolve_or_create_contact.
"""
from __future__ import annotations

import hashlib
import importlib
import logging
from dataclasses import dataclass, field
from typing import Iterable, Optional

from sqlalchemy import text

logger = logging.getLogger("uvicorn.error")

LOCK_TIMEOUT = "5s"
SCHEMAS = ("trip", "we_travel", "tours", "brevo")

# ── Architecture Trips Club application (contract used by the trips site) ──
# POST /api/v1/trip/inquiries with inquiryType "Club Membership Application"
# (any case) or destination "Club Membership" is a club application; a second
# one for the same email gets HTTP 409 club_already_registered.
CLUB_INQUIRY_TYPE = "club membership application"
CLUB_DESTINATION = "club membership"
CLUB_INDEX = "uq_trip_inquiries_club_email_ci"
CLUB_PREDICATE = (
    "(lower(btrim(coalesce(inquiry_type, ''))) = 'club membership application' "
    "OR lower(btrim(coalesce(destination, ''))) = 'club membership')"
)
CLUB_ALREADY_REGISTERED = {
    "code": "club_already_registered",
    "message": "This email address is already registered for the Architecture Trips Club.",
}
NEWSLETTER_INDEX = "uq_trip_newsletter_email_ci"


def normalize_email(value: Optional[str]) -> str:
    """The comparison key of every case-insensitive email index below."""
    return (value or "").strip().lower()


def is_club_application(inquiry_type: Optional[str], destination: Optional[str]) -> bool:
    """Python twin of CLUB_PREDICATE (keep both in sync)."""
    return ((inquiry_type or "").strip().lower() == CLUB_INQUIRY_TYPE
            or (destination or "").strip().lower() == CLUB_DESTINATION)


def violated_constraint(exc: BaseException) -> Optional[str]:
    """Name of the unique index / constraint an IntegrityError hit (psycopg2),
    or None when it can't be told."""
    orig = getattr(exc, "orig", None)
    diag = getattr(orig, "diag", None)
    name = getattr(diag, "constraint_name", None)
    if name:
        return name
    message = str(orig or exc)
    for candidate in [u.name for u in PLANNED_UNIQUE]:
        if candidate in message:
            return candidate
    return None


# ════════════════════════════════════════════════════════════════════════════
#  Planned constraints
# ════════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class UniqueIndex:
    name: str
    schema: str
    table: str
    keys: tuple            # SQL expressions of the index
    columns: tuple         # columns that must exist for the index to make sense
    where: Optional[str] = None
    reason: str = ""
    id_column: str = "id"

    @property
    def qualified(self) -> str:
        return f"{self.schema}.{self.table}"

    @property
    def label(self) -> str:
        cond = f" WHERE {self.where}" if self.where else ""
        return f"UNIQUE {self.qualified} ({', '.join(self.keys)}){cond}"

    def ddl(self) -> str:
        cond = f" WHERE {self.where}" if self.where else ""
        return (f"CREATE UNIQUE INDEX IF NOT EXISTS {self.name} "
                f"ON {self.qualified} ({', '.join(self.keys)}){cond}")

    def _filter(self) -> str:
        parts = [f"({k}) IS NOT NULL" for k in self.keys]
        if self.where:
            parts.append(f"({self.where})")
        return " AND ".join(parts)

    def violations_sql(self) -> str:
        """Number of duplicate groups and of rows inside them."""
        positions = ", ".join(str(i + 1) for i in range(len(self.keys)))
        return (
            "SELECT count(*), coalesce(sum(n), 0) FROM ("
            f"SELECT {', '.join(self.keys)}, count(*) AS n FROM {self.qualified} "
            f"WHERE {self._filter()} GROUP BY {positions} HAVING count(*) > 1) d"
        )

    def samples_sql(self, limit: int = 20) -> str:
        """Duplicate groups with the ids of their rows (for the dry-run report)."""
        key = " || ' | ' || ".join(f"coalesce(({k})::text, '')" for k in self.keys)
        return (
            f"SELECT {key} AS dup_key, count(*) AS n, "
            f"string_agg({self.id_column}::text, ', ' ORDER BY {self.id_column}::text) AS ids "
            f"FROM {self.qualified} WHERE {self._filter()} "
            f"GROUP BY {', '.join(self.keys)} HAVING count(*) > 1 ORDER BY count(*) DESC LIMIT {int(limit)}"
        )


@dataclass(frozen=True)
class NotNull:
    schema: str
    table: str
    column: str
    reason: str = ""

    @property
    def qualified(self) -> str:
        return f"{self.schema}.{self.table}"

    @property
    def name(self) -> str:
        return f"nn_{self.table}_{self.column}"

    @property
    def label(self) -> str:
        return f"NOT NULL {self.qualified}.{self.column}"

    def ddl(self) -> str:
        return f"ALTER TABLE {self.qualified} ALTER COLUMN {self.column} SET NOT NULL"

    def violations_sql(self) -> str:
        return f"SELECT count(*), count(*) FROM {self.qualified} WHERE {self.column} IS NULL"


_NOT_BLANK = "{col} IS NOT NULL AND btrim({col}) <> ''"

PLANNED_UNIQUE: list[UniqueIndex] = [
    UniqueIndex(
        CLUB_INDEX, "trip", "inquiries", ("lower(btrim(email))",), ("email", "inquiry_type", "destination"),
        where=CLUB_PREDICATE,
        reason="one Architecture Trips Club application per email (other enquiry types may repeat)",
    ),
    UniqueIndex(
        NEWSLETTER_INDEX, "trip", "newsletter_subscriptions", ("lower(btrim(email))",), ("email",),
        reason="one newsletter subscription per email, ignoring case and blanks",
    ),
    UniqueIndex(
        "uq_we_travel_trips_trip_ref_ci", "we_travel", "trips", ("lower(btrim(trip_ref))",), ("trip_ref",),
        where=_NOT_BLANK.format(col="trip_ref"),
        reason="Trip ID unique ignoring case (admin rule since 25/11, now in the database)",
    ),
    UniqueIndex(
        "uq_we_travel_users_email_ci", "we_travel", "users", ("lower(btrim(email))",), ("email",),
        where=_NOT_BLANK.format(col="email"),
        reason="one Admin Portal / customer account per email",
    ),
    UniqueIndex(
        "uq_we_travel_contacts_email_ci", "we_travel", "contacts", ("lower(btrim(email))",), ("email",),
        where=_NOT_BLANK.format(col="email"),
        reason="one CRM contact per email (contacts without an email are allowed)",
    ),
    UniqueIndex(
        "uq_brevo_contacts_email_ci", "brevo", "contacts", ("lower(btrim(email))",), ("email",),
        reason="one marketing contact per email, ignoring case",
    ),
    UniqueIndex(
        "uq_we_travel_discounts_code_ci", "we_travel", "discounts", ("lower(btrim(code))",), ("code",),
        where=_NOT_BLANK.format(col="code"),
        reason="discount codes are typed by customers in any case (MOT already matches case-insensitively)",
    ),
    UniqueIndex(
        "uq_we_travel_payments_idempotency_key", "we_travel", "payments", ("idempotency_key",), ("idempotency_key",),
        where="idempotency_key IS NOT NULL",
        reason="a payment provider idempotency key identifies one payment",
    ),
    UniqueIndex(
        "uq_we_travel_mot_bookings_reference", "we_travel", "mot_bookings", ("reference",), ("reference",),
        where="reference IS NOT NULL",
        reason="Make-Your-Own-Trip booking reference (MOT-XXXXXX) shown to the customer and used for bank transfers",
    ),
]

PLANNED_NOT_NULL: list[NotNull] = [
    NotNull("we_travel", "booking_participants", "booking_id",
            reason="a traveller always belongs to a booking (every writer sets it)"),
]


# ════════════════════════════════════════════════════════════════════════════
#  Model drift: UNIQUEs declared in the models but missing in the database
# ════════════════════════════════════════════════════════════════════════════
_MODEL_MODULES = (
    "backend.we_travel_service.app.models",
    "backend.trip-service.app.models",
    "backend.tours_service.app.models",
    "backend.brevo_services.app.models",
)


def _metadatas():
    seen = []
    for module_name in _MODEL_MODULES:
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:  # noqa: BLE001 - a missing service never blocks startup
            logger.warning("[Warning] Unique constraints 02/12: models %s not loaded: %s", module_name, exc)
            continue
        base = getattr(module, "Base", None)
        metadata = getattr(base, "metadata", None)
        if metadata is not None and all(metadata is not m for m in seen):
            seen.append(metadata)
    return seen


def model_unique_sets() -> list[tuple[str, str, tuple]]:
    """(schema, table, columns) for every unique column set the models declare
    in the trip / we_travel / tours / brevo schemas (primary keys excluded)."""
    from sqlalchemy import UniqueConstraint

    found = set()
    for metadata in _metadatas():
        for table in metadata.tables.values():
            if table.schema not in SCHEMAS:
                continue
            sets = []
            for constraint in table.constraints:
                if isinstance(constraint, UniqueConstraint):
                    sets.append(tuple(c.name for c in constraint.columns))
            for index in table.indexes:
                if index.unique and index.expressions and all(hasattr(e, "table") for e in index.expressions):
                    sets.append(tuple(c.name for c in index.columns))
            for column in table.columns:
                if column.unique:
                    sets.append((column.name,))
            for cols in sets:
                if cols:
                    found.add((table.schema, table.name, tuple(cols)))
    return sorted(found)


def drift_index_name(schema: str, table: str, cols: Iterable[str]) -> str:
    base = f"uq_{schema}_{table}_{'_'.join(cols)}"
    if len(base) <= 63:
        return base
    digest = hashlib.sha1(base.encode()).hexdigest()[:8]
    return f"{base[:54]}_{digest}"


def _drift_constraints() -> list[UniqueIndex]:
    return [
        UniqueIndex(
            drift_index_name(schema, table, cols), schema, table,
            tuple(f'"{c}"' for c in cols), tuple(cols),
            reason="declared unique in the SQLAlchemy model",
            id_column=_primary_key_of(schema, table) or "ctid",
        )
        for schema, table, cols in model_unique_sets()
    ]


def _primary_key_of(schema: str, table: str) -> Optional[str]:
    for metadata in _metadatas():
        t = metadata.tables.get(f"{schema}.{table}")
        if t is not None and len(t.primary_key.columns) == 1:
            return next(iter(t.primary_key.columns)).name
    return None


# ════════════════════════════════════════════════════════════════════════════
#  Read-only inspection (used by the migration AND the dry-run report)
# ════════════════════════════════════════════════════════════════════════════
def _table_columns(conn, schema: str, table: str) -> Optional[set]:
    rows = conn.execute(text(
        "SELECT column_name, is_nullable FROM information_schema.columns "
        "WHERE table_schema = :s AND table_name = :t"
    ), {"s": schema, "t": table}).fetchall()
    if not rows:
        return None
    return {r[0] for r in rows}


def _nullable(conn, schema: str, table: str, column: str) -> Optional[bool]:
    row = conn.execute(text(
        "SELECT is_nullable FROM information_schema.columns "
        "WHERE table_schema = :s AND table_name = :t AND column_name = :c"
    ), {"s": schema, "t": table, "c": column}).fetchone()
    return None if row is None else row[0] == "YES"


def _index_exists(conn, schema: str, name: str) -> bool:
    return conn.execute(text(
        "SELECT 1 FROM pg_indexes WHERE schemaname = :s AND indexname = :n"
    ), {"s": schema, "n": name}).fetchone() is not None


def _plain_unique_sets(conn, schema: str, table: str) -> list[frozenset]:
    """Column sets of the plain (no expression, no WHERE) unique indexes /
    constraints / primary key of a table."""
    rows = conn.execute(text(
        "SELECT array_agg(a.attname::text) "
        "FROM pg_index i "
        "JOIN pg_class c ON c.oid = i.indrelid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = ANY (i.indkey) "
        "WHERE n.nspname = :s AND c.relname = :t AND i.indisunique AND i.indisvalid "
        "AND i.indpred IS NULL AND i.indexprs IS NULL "
        "GROUP BY i.indexrelid"
    ), {"s": schema, "t": table}).fetchall()
    return [frozenset(r[0]) for r in rows if r[0]]


@dataclass
class Status:
    constraint: object
    state: str              # present | created | clean | violations | missing_table | missing_column | failed
    groups: int = 0         # duplicate groups / NULL rows
    rows: int = 0
    detail: str = ""
    samples: list = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.constraint.label


def inspect_unique(conn, c: UniqueIndex, *, drift: bool = False, samples: int = 0) -> Status:
    columns = _table_columns(conn, c.schema, c.table)
    if columns is None:
        return Status(c, "missing_table")
    missing = [col for col in c.columns if col not in columns]
    if missing:
        return Status(c, "missing_column", detail=", ".join(missing))
    if _index_exists(conn, c.schema, c.name):
        return Status(c, "present")
    if drift and frozenset(c.columns) in _plain_unique_sets(conn, c.schema, c.table):
        return Status(c, "present")
    groups, rows = conn.execute(text(c.violations_sql())).fetchone()
    status = Status(c, "violations" if groups else "clean", int(groups or 0), int(rows or 0))
    if groups and samples:
        status.samples = [tuple(r) for r in conn.execute(text(c.samples_sql(samples))).fetchall()]
    return status


def inspect_not_null(conn, c: NotNull) -> Status:
    nullable = _nullable(conn, c.schema, c.table, c.column)
    if nullable is None:
        return Status(c, "missing_table" if _table_columns(conn, c.schema, c.table) is None else "missing_column")
    if not nullable:
        return Status(c, "present")
    groups, rows = conn.execute(text(c.violations_sql())).fetchone()
    return Status(c, "violations" if groups else "clean", int(groups or 0), int(rows or 0))


def inspect_all(engine, *, samples: int = 0) -> list[Status]:
    """Status of every planned constraint. Read-only (SELECTs only)."""
    statuses = []
    planned = [(c, False) for c in PLANNED_UNIQUE] + [(c, True) for c in _drift_constraints()]
    for c, drift in planned:
        try:
            with engine.connect() as conn:
                statuses.append(inspect_unique(conn, c, drift=drift, samples=samples))
        except Exception as exc:  # noqa: BLE001
            statuses.append(Status(c, "failed", detail=_first_line(exc)))
    for c in PLANNED_NOT_NULL:
        try:
            with engine.connect() as conn:
                statuses.append(inspect_not_null(conn, c))
        except Exception as exc:  # noqa: BLE001
            statuses.append(Status(c, "failed", detail=_first_line(exc)))
    return statuses


def _first_line(exc: BaseException) -> str:
    return (str(exc).strip().splitlines() or [exc.__class__.__name__])[0][:300]


# ════════════════════════════════════════════════════════════════════════════
#  Migration
# ════════════════════════════════════════════════════════════════════════════
def run_unique_constraints_migrations(engine) -> list[Status]:
    """Create every planned constraint whose data is clean; skip (and warn
    about) the others. Never modifies a row. Safe to run on every start."""
    if engine.dialect.name != "postgresql":
        logger.info("Unique constraints 02/12: skipped (not PostgreSQL)")
        return []
    results = []
    for status in inspect_all(engine):
        c = status.constraint
        if status.state == "clean":
            try:
                with engine.begin() as conn:
                    conn.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
                    conn.execute(text(c.ddl()))
                status.state = "created"
                logger.info("Unique constraints 02/12: created %s", c.label)
            except Exception as exc:  # noqa: BLE001 - keep starting up, report what failed
                status.state = "failed"
                status.detail = _first_line(exc)
                logger.warning("[Warning] Unique constraints 02/12: %s not created: %s", c.label, status.detail)
        elif status.state == "violations":
            what = "NULL row(s)" if isinstance(c, NotNull) else f"duplicate group(s) ({status.rows} rows)"
            logger.warning(
                "[Warning] Unique constraints 02/12: SKIPPED %s - the data has %d %s. No row was changed; "
                "run we_travel_service/scripts/report_duplicates_021226.py, merge them, restart.",
                c.label, status.groups, what,
            )
        elif status.state == "failed":
            logger.warning("[Warning] Unique constraints 02/12: could not check %s: %s", c.label, status.detail)
        results.append(status)
    created = sum(1 for s in results if s.state == "created")
    skipped = sum(1 for s in results if s.state == "violations")
    logger.info("Unique constraints 02/12: %d created, %d skipped (data violates them), %d already present",
                created, skipped, sum(1 for s in results if s.state == "present"))
    return results

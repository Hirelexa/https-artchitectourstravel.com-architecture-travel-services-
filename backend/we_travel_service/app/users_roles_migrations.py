"""cf261126 users: idempotent startup migrations for the two Admin Portal
permission levels (client feedback 26/11, Users & access).

Called after ``Base.metadata.create_all`` from BOTH we_travel_service/app/app.py
(service run on its own) and the root main.py lifespan (mounted sub-app
lifespans never run). Each statement runs in its own transaction, so one
failure never rolls back the others; re-running is a no-op.

``we_travel.users.role`` is a native Postgres enum (type ``userrole``, created
by SQLAlchemy's ``Enum(UserRole)``). Its labels are the enum NAMES in upper
case ('ADMIN', 'MANAGER', 'STAFF', ...), not the lower-case values; see
backend/database.py, which adds 'MANAGER' / 'STAFF' to older databases.
"""
from sqlalchemy import text

USERS_ROLES_STATEMENTS = [
    # Older databases created the type before STAFF existed. ADD VALUE can't
    # share a transaction with statements that use the new label, which is
    # why every statement here has its own transaction.
    "ALTER TYPE userrole ADD VALUE IF NOT EXISTS 'STAFF'",
    # U5: a user invited by a Master User who hasn't set a password yet.
    "ALTER TABLE we_travel.users ADD COLUMN IF NOT EXISTS invite_pending BOOLEAN DEFAULT FALSE",
    # U1: the legacy "manager" role is a Staff User now. role::text also
    # covers a database where the column is a plain VARCHAR.
    "UPDATE we_travel.users SET role = 'STAFF' WHERE role::text IN ('MANAGER', 'manager')",
]


def run_users_roles_migrations(engine) -> None:
    for statement in USERS_ROLES_STATEMENTS:
        try:
            with engine.begin() as conn:
                conn.execute(text(statement))
        except Exception as exc:  # keep starting up; report what failed
            print(f"[Warning] cf261126 users migration failed: {statement[:70]}... ({exc})")

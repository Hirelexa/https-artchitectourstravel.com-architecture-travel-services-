"""Run startup DDL so that one failing statement never undoes the others.

The startup blocks used to run every ``ALTER TABLE ... ADD COLUMN IF NOT
EXISTS`` / ``CREATE`` / ``UPDATE`` inside ONE ``engine.begin()`` with a single
``except``: when any statement failed, the whole transaction rolled back, so
columns the models need were never added and every query on those tables
returned 500. Audit 30/11: in the we_travel app's own lifespan the
``itinerary_docs`` status backfill always fails on a database created by
SQLAlchemy ('Draft' is not a label of the native enum), which took
``blog_posts.cities`` down with it; production (root main.py) never had that
column add at all — it does now.

``per_statement`` is a drop-in for ``engine.begin()`` in those blocks::

    with per_statement(engine, "we_travel startup migration") as conn:
        conn.execute(text("ALTER TABLE ..."))
        conn.execute(text("UPDATE ..."))

Each ``conn.execute`` runs in its own transaction (same rule as
mot_migrations / reports_migrations). A failure is logged with the statement
and the error, and the next statement still runs.

Used by we_travel_service/app/app.py, the root main.py lifespan (the one
production runs: mounted sub-app lifespans never fire), tours_service/app/app.py
and backend/database.py.
"""
import logging
from contextlib import contextmanager

logger = logging.getLogger("uvicorn.error")


def _one_line(statement) -> str:
    return " ".join(str(statement).split())[:160]


class StatementRunner:
    """Connection-like object whose ``execute`` commits each statement on its own."""

    def __init__(self, engine, label: str = "startup migration"):
        self.engine = engine
        self.label = label
        self.failed = []  # (statement, error) pairs, for callers and tests

    def execute(self, statement, *args, **kwargs):
        try:
            with self.engine.begin() as conn:
                return conn.execute(statement, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - keep starting up, report what failed
            error = (str(exc).strip().splitlines() or [exc.__class__.__name__])[0]
            self.failed.append((str(statement), error))
            logger.warning("[Warning] %s step failed: %s -> %s", self.label, _one_line(statement), error)
            return None


@contextmanager
def per_statement(engine, label: str = "startup migration"):
    runner = StatementRunner(engine, label)
    yield runner
    if runner.failed:
        logger.warning("[Warning] %s: %d statement(s) failed, the others were applied", label, len(runner.failed))

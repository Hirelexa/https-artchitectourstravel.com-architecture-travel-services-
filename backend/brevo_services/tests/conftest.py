"""Test harness for backend/brevo_services (plan Step 18 / Phase 28).

Follows the same convention as backend/tours_service/tests (see its
conftest.py + pytest.ini): a plain pytest.ini with `pythonpath = .`, FastAPI's
TestClient against the real app, and — matching this codebase's existing
practice — the *actual* dev Postgres database (BREVO_DB_*/DATABASE_URL env
vars), not an isolated/mocked one. Run from this directory:

    cd backend/brevo_services && pytest

Requires a reachable Postgres instance with the `brevo` schema creatable
(ensure_schema()/create_all() run automatically via the `db` fixture below,
same as the app's own startup lifespan) — these tests were authored and
verified for import/collection correctness in this environment, but actually
*running* them needs that live DB connection, which this environment does
not have.
"""
import uuid

import pytest
from fastapi.testclient import TestClient
from jose import jwt

from app.app import app
from app.config import settings
from app.db_config import Base, SessionLocal, engine, ensure_schema


@pytest.fixture(scope="session", autouse=True)
def _prepare_schema():
    ensure_schema()
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def _make_token(role: str) -> str:
    return jwt.encode(
        {"sub": f"test-{role}-{uuid.uuid4().hex[:8]}", "type": "access", "role": role},
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )


@pytest.fixture()
def admin_headers():
    return {"Authorization": f"Bearer {_make_token('admin')}"}


@pytest.fixture()
def user_headers():
    """A logged-in but non-admin user — for asserting admin-only endpoints
    correctly reject them (403), and non-admin-only ones still work."""
    return {"Authorization": f"Bearer {_make_token('staff')}"}


def unique_email(prefix: str = "test") -> str:
    return f"{prefix}.{uuid.uuid4().hex[:10]}@example-test.invalid"

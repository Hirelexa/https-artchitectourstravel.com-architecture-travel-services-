import pytest
from fastapi.testclient import TestClient

from app import seed
from app.app import _inquiry_hits, app


@pytest.fixture(scope="session", autouse=True)
def seeded_database():
    seed.run()


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def reset_rate_limiter():
    _inquiry_hits.clear()
    yield
    _inquiry_hits.clear()

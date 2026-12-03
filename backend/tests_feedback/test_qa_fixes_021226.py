"""Regression tests for the QA findings on the 02/12 round."""
import importlib
import os
import time

os.environ.setdefault("DB_USER", "test")
os.environ.setdefault("DB_PASSWORD", "test")

import pytest  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402

from backend.we_travel_service.app.utils import google_reviews as gr  # noqa: E402
from backend.we_travel_service.app import crud as wt_crud  # noqa: E402

email_service = importlib.import_module("backend.trip-service.app.email_service")


@pytest.fixture()
def stale_cache(monkeypatch):
    monkeypatch.setattr(gr, "is_configured", lambda: True)
    snapshot = {"api": "places", "reviews": [{"author_name": "A"}], "fetched_at": 0.0}
    gr.reset_cache()
    gr._cache.update(data=snapshot, fetched_at=time.time() - gr.CACHE_TTL_SECONDS - 5, failed_at=0.0)
    yield snapshot
    gr.reset_cache()


def test_stale_cache_is_served_while_another_request_refreshes(stale_cache, monkeypatch):
    def slow_refresh(now):  # must never run: the lock is busy
        raise AssertionError("a second request must not refresh nor wait")

    monkeypatch.setattr(gr, "_refresh", slow_refresh)
    assert gr._lock.acquire(blocking=False)  # another request is refreshing
    try:
        started = time.time()
        assert gr._load() is stale_cache
        assert time.time() - started < 1
    finally:
        gr._lock.release()


def test_stale_cache_is_refreshed_when_nobody_else_is(stale_cache, monkeypatch):
    fresh = {"api": "places", "reviews": []}
    monkeypatch.setattr(gr, "_refresh", lambda now: fresh)
    assert gr._load() is fresh
    assert not gr._lock.locked()


def test_club_confirmation_uses_the_same_rule_as_the_duplicate_check(monkeypatch):
    keys = []
    monkeypatch.setattr(email_service, "_send_registry", lambda to, key, lang, v, attachments=None: keys.append(key) or True)
    email_service.send_inquiry_confirmation_email(
        "ana@example.com", "Ana", "", "en", inquiry_type="General", destination="Club Membership",
    )
    assert keys == ["club_application_confirmation"]


class _Orig(Exception):
    def __init__(self, message, pgcode=None):
        super().__init__(message)
        self.pgcode = pgcode


@pytest.mark.parametrize(
    "orig, expected",
    [
        (_Orig('duplicate key value violates unique constraint "trips_slug_key"', "23505"), True),
        (_Orig("UNIQUE constraint failed: trips.slug"), True),  # SQLite
        (_Orig('null value in column "title" violates not-null constraint', "23502"), False),
        (_Orig('insert or update violates foreign key constraint', "23503"), False),
    ],
)
def test_only_unique_violations_are_reported_as_already_used(orig, expected):
    assert wt_crud._is_unique_violation(IntegrityError("INSERT ...", {}, orig)) is expected

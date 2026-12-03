"""Client feedback 02/12 §1.1 / §1.2 — reviews: newest first, and all the
Google reviews instead of "only 4".

Google is mocked (no API key / OAuth account needed):

* Places API (legacy): Google's 5-review cap, newest + most-relevant requests
  merged and de-duplicated, original language requested, rating-only reviews
  counted but not listed; REQUEST_DENIED → Places API (New).
* Business Profile API: 3 pages → all 38 reviews, OAuth token refresh (and a
  forced refresh on 401), star enum, "(Original)" text kept, failure → last
  good cache, then Places, then the admin's reviews only; cache / retry pause.
* /site-reviews: one merged list newest-first by real review date, no cap,
  the admin's manual order respected, duplicates shown once, optional age
  cut-off that never empties the section; /summary from the same source.

Runs on an in-memory SQLite database:
``python -m pytest backend/tests_feedback/test_reviews_021226.py``.
"""
import json
import os
import sys
from datetime import datetime, timezone

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from backend.we_travel_service.app import models, site_settings  # noqa: E402
from backend.we_travel_service.app.config import settings  # noqa: E402
from backend.we_travel_service.app.db_config import get_db  # noqa: E402
from backend.we_travel_service.app.middleware.auth import get_optional_user, require_staff  # noqa: E402
from backend.we_travel_service.app.routers.v1 import site_reviews  # noqa: E402
from backend.we_travel_service.app.utils import google_reviews as gr  # noqa: E402

GOOGLE_KEYS = (
    "GOOGLE_PLACES_API_KEY", "GOOGLE_PLACE_ID", "GOOGLE_BUSINESS_ACCOUNT_ID", "GOOGLE_BUSINESS_LOCATION_ID",
    "GOOGLE_BUSINESS_REFRESH_TOKEN", "GOOGLE_BUSINESS_CLIENT_ID", "GOOGLE_BUSINESS_CLIENT_SECRET",
)


# ───────────────────────────────────────────── helpers

class Clock:
    def __init__(self, now=1_780_000_000.0):
        self.now = now

    def time(self):
        return self.now


class FakeGoogle:
    """Stands in for the ``httpx`` module inside google_reviews: the first
    (method, url fragment) route that matches answers; every call is kept."""

    def __init__(self, routes):
        self.routes = list(routes)
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        return self._answer("GET", url, params=params, headers=headers)

    def post(self, url, data=None, timeout=None):
        return self._answer("POST", url, data=data)

    def _answer(self, method, url, params=None, headers=None, data=None):
        call = {"method": method, "url": url, "params": dict(params or {}), "headers": dict(headers or {}),
                "data": dict(data or {})}
        self.calls.append(call)
        for m, frag, resp in self.routes:
            if m == method and frag in url:
                status, body = resp(call) if callable(resp) else resp
                return httpx.Response(status, json=body, request=httpx.Request(method, url))
        raise AssertionError(f"unexpected Google call {method} {url}")

    def find(self, method, frag):
        return [c for c in self.calls if c["method"] == method and frag in c["url"]]


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    for key in GOOGLE_KEYS:
        monkeypatch.setattr(settings, key, "")
    monkeypatch.setattr(settings, "REVIEWS_MAX_AGE_YEARS", 0)
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    clock = Clock()
    monkeypatch.setattr(gr, "time", clock)
    gr.reset_cache()
    site_settings._cache.clear()
    yield clock
    gr.reset_cache()
    site_settings._cache.clear()


def use_google(monkeypatch, routes):
    fake = FakeGoogle(routes)
    monkeypatch.setattr(gr, "httpx", fake)
    return fake


def places_config(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_PLACES_API_KEY", "places-key")
    monkeypatch.setattr(settings, "GOOGLE_PLACE_ID", "ChIJ-place")


def gbp_config(monkeypatch, reuse_crm_client=False):
    monkeypatch.setattr(settings, "GOOGLE_BUSINESS_ACCOUNT_ID", "accounts/111")
    monkeypatch.setattr(settings, "GOOGLE_BUSINESS_LOCATION_ID", "locations/222")
    monkeypatch.setattr(settings, "GOOGLE_BUSINESS_REFRESH_TOKEN", "refresh-1")
    if reuse_crm_client:
        monkeypatch.setenv("GOOGLE_CLIENT_ID", "crm-client")
        monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "crm-secret")
    else:
        monkeypatch.setattr(settings, "GOOGLE_BUSINESS_CLIENT_ID", "gbp-client")
        monkeypatch.setattr(settings, "GOOGLE_BUSINESS_CLIENT_SECRET", "gbp-secret")


def ts(y, m, d):
    return int(datetime(y, m, d, 12, tzinfo=timezone.utc).timestamp())


def rfc(y, m, d):
    return datetime(y, m, d, 12, tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def legacy_review(author, stamp, text="Great tour", rating=5):
    return {"author_name": author, "author_url": f"https://maps.google.com/contrib/{author}", "rating": rating,
            "text": text, "time": stamp, "relative_time_description": "a while ago", "language": "en"}


NEWEST = [
    legacy_review("Ana", ts(2026, 11, 20), "Wonderful trip to Japan"),
    legacy_review("Ben", ts(2026, 10, 1), "Superb guides"),
    legacy_review("Cid", ts(2026, 6, 15), "Very well organised"),
    legacy_review("Dee", ts(2025, 12, 1), ""),  # stars only, no text
    legacy_review("Eve", ts(2025, 9, 1), "Excellent architecture tour"),
]
RELEVANT = [
    NEWEST[1],                                   # also among the newest
    legacy_review("Fay", ts(2019, 5, 1), "Old but relevant"),
    NEWEST[4],                                   # also among the newest
    legacy_review("Gus", ts(2018, 3, 1), "Older still"),
    legacy_review("Hal", ts(2021, 7, 1), "Lovely"),
]


def legacy_route(call):
    if call["params"].get("reviews_sort") == "newest":
        return 200, {"status": "OK", "result": {"reviews": NEWEST, "rating": 4.9, "user_ratings_total": 38,
                                                "url": "https://maps.google.com/?cid=42"}}
    return 200, {"status": "OK", "result": {"reviews": RELEVANT}}


def gbp_review(i):
    """Review i of 38, i = 0 newest (one every 20 days back from 30/11/2026)."""
    day = datetime(2026, 11, 30, 12, tzinfo=timezone.utc).timestamp() - i * 20 * 86400
    when = datetime.fromtimestamp(day, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    review = {
        "name": f"accounts/111/locations/222/reviews/r{i}",
        "reviewId": f"r{i}",
        "reviewer": {"displayName": f"Reviewer {i}", "isAnonymous": False},
        "starRating": "FIVE" if i % 7 else "FOUR",
        "comment": f"Review number {i}: a wonderful architecture trip.",
        "createTime": when,
        "updateTime": when,
    }
    if i == 0:
        review["comment"] = ("(Translated by Google) Very good trip\n\n(Original)\n"
                             "Viaje muy bueno, guías excelentes.")
    if i == 1:
        review["reviewer"] = {"isAnonymous": True}
    return review


GBP_REVIEWS = [gbp_review(i) for i in range(38)]


def gbp_pages(call):
    token = call["params"].get("pageToken")
    if token is None:
        return 200, {"reviews": GBP_REVIEWS[:15], "averageRating": 4.87, "totalReviewCount": 38, "nextPageToken": "p2"}
    if token == "p2":
        return 200, {"reviews": GBP_REVIEWS[15:30], "averageRating": 4.87, "totalReviewCount": 38, "nextPageToken": "p3"}
    if token == "p3":
        return 200, {"reviews": GBP_REVIEWS[30:], "averageRating": 4.87, "totalReviewCount": 38}
    raise AssertionError(token)


TOKEN_OK = ("POST", "oauth2.googleapis.com/token", (200, {"access_token": "at-1", "expires_in": 3600}))
GBP_OK = ("GET", "mybusiness.googleapis.com/v4/accounts/111/locations/222/reviews", gbp_pages)


# ───────────────────────────────────────────── Places API

def test_not_configured_makes_no_call(monkeypatch):
    fake = use_google(monkeypatch, [])
    assert gr.fetch_google_reviews() is None
    assert gr.fetch_google_summary() is None
    assert fake.calls == []


def test_places_newest_and_relevant_merged_and_deduped(monkeypatch):
    places_config(monkeypatch)
    fake = use_google(monkeypatch, [("GET", "maps/api/place/details/json", legacy_route)])

    reviews = gr.fetch_google_reviews()

    calls = fake.find("GET", "place/details")
    assert [c["params"]["reviews_sort"] for c in calls] == ["newest", "most_relevant"]
    assert all(c["params"]["reviews_no_translations"] == "true" for c in calls)
    assert all(c["params"]["fields"].startswith("reviews") for c in calls)
    # 5 + 5 with 2 in common = 8 distinct; Dee left stars only → 7 listed.
    assert [r["author_name"] for r in reviews] == ["Ana", "Ben", "Cid", "Eve", "Hal", "Fay", "Gus"]
    assert len({r["id"] for r in reviews}) == 7
    assert reviews[0]["created_at"] == ts(2026, 11, 20)  # the real Google timestamp
    assert gr._cache["data"]["rating_only"] == 1
    summary = gr.fetch_google_summary()
    assert summary == {"rating": 4.9, "total": 38, "url": "https://maps.google.com/?cid=42", "api": "places"}
    assert len(fake.calls) == 2  # the summary came from the same cached fetch


def test_places_legacy_denied_uses_places_new(monkeypatch):
    places_config(monkeypatch)
    new_reviews = [
        {"rating": 5, "publishTime": "2026-11-02T09:30:00.123456789Z",
         "text": {"text": "Translated text", "languageCode": "en"},
         "originalText": {"text": "Texte original", "languageCode": "fr"},
         "authorAttribution": {"displayName": "Zoé", "uri": "https://maps.google.com/contrib/z"}},
        {"rating": 4, "publishTime": "2025-01-10T10:00:00Z", "text": {"text": "Good"},
         "authorAttribution": {"displayName": "Yan"}},
    ]
    fake = use_google(monkeypatch, [
        ("GET", "maps/api/place/details/json",
         (200, {"status": "REQUEST_DENIED", "error_message": "You're calling a legacy API, which is not enabled"})),
        ("GET", "places.googleapis.com/v1/places/ChIJ-place",
         (200, {"rating": 4.8, "userRatingCount": 38, "googleMapsUri": "https://maps.google.com/?cid=7",
                "reviews": new_reviews})),
    ])

    reviews = gr.fetch_google_reviews()

    new_call = fake.find("GET", "places.googleapis.com")[0]
    assert new_call["headers"]["X-Goog-Api-Key"] == "places-key"
    assert "reviews" in new_call["headers"]["X-Goog-FieldMask"]
    assert [r["content"] for r in reviews] == ["Texte original", "Good"]  # reviewer's own words
    assert reviews[0]["created_at"] == int(datetime(2026, 11, 2, 9, 30, tzinfo=timezone.utc).timestamp())
    assert gr.fetch_google_summary()["api"] == "places_new"
    assert gr.fetch_google_summary()["total"] == 38


def test_failure_pauses_retries_then_recovers(monkeypatch, _isolated):
    places_config(monkeypatch)
    fake = use_google(monkeypatch, [("GET", "maps/api/place/details/json", (500, {}))])
    assert gr.fetch_google_reviews() is None
    assert gr.google_status()["error"].startswith("places:")
    n = len(fake.calls)
    assert gr.fetch_google_reviews() is None
    assert len(fake.calls) == n  # no new attempt for RETRY_AFTER_FAILURE_SECONDS

    fake.routes = [("GET", "maps/api/place/details/json", legacy_route)]
    _isolated.now += gr.RETRY_AFTER_FAILURE_SECONDS + 1
    assert len(gr.fetch_google_reviews()) == 7
    assert gr.google_status()["error"] is None


def test_cache_serves_without_calling_google(monkeypatch, _isolated):
    places_config(monkeypatch)
    fake = use_google(monkeypatch, [("GET", "maps/api/place/details/json", legacy_route)])
    gr.fetch_google_reviews()
    gr.fetch_google_reviews()
    gr.fetch_google_summary()
    assert len(fake.calls) == 2
    _isolated.now += gr.CACHE_TTL_SECONDS + 1
    gr.fetch_google_reviews()
    assert len(fake.calls) == 4


# ───────────────────────────────────────────── Business Profile API

def test_business_profile_paginates_all_38(monkeypatch):
    gbp_config(monkeypatch)
    places_config(monkeypatch)  # configured too, but Business Profile wins
    fake = use_google(monkeypatch, [TOKEN_OK, GBP_OK])

    reviews = gr.fetch_google_reviews()

    assert len(reviews) == 38
    pages = fake.find("GET", "mybusiness")
    assert [c["params"].get("pageToken") for c in pages] == [None, "p2", "p3"]
    assert all(c["params"]["pageSize"] == 50 for c in pages)
    assert all(c["headers"]["Authorization"] == "Bearer at-1" for c in pages)
    token = fake.find("POST", "oauth2")
    assert len(token) == 1  # one refresh, reused for every page
    assert token[0]["data"] == {"client_id": "gbp-client", "client_secret": "gbp-secret",
                                "refresh_token": "refresh-1", "grant_type": "refresh_token"}
    assert not fake.find("GET", "place/details")
    # newest first, real timestamps, enum → stars, original language, anonymous
    stamps = [r["created_at"] for r in reviews]
    assert stamps == sorted(stamps, reverse=True)
    assert reviews[0]["created_at"] == ts(2026, 11, 30)
    assert reviews[0]["content"] == "Viaje muy bueno, guías excelentes."
    assert reviews[1]["author_name"] == "Google user"
    assert {r["rating"] for r in reviews} == {4, 5}
    assert reviews[7]["rating"] == 4  # i = 7 → "FOUR"
    # Business Profile has no listing link; the Place ID (configured here) gives one.
    assert gr.fetch_google_summary() == {"rating": 4.9, "total": 38, "api": "business_profile",
                                         "url": "https://www.google.com/maps/place/?q=place_id:ChIJ-place"}
    status = gr.google_status()
    assert status["active"] == "business_profile" and status["reviews_listed"] == 38
    assert status["configured"] == {"business_profile": True, "places": True}


def test_business_profile_reuses_crm_oauth_client(monkeypatch):
    gbp_config(monkeypatch, reuse_crm_client=True)
    fake = use_google(monkeypatch, [TOKEN_OK, GBP_OK])
    assert gr.business_profile_configured()
    assert len(gr.fetch_google_reviews()) == 38
    assert fake.find("POST", "oauth2")[0]["data"]["client_id"] == "crm-client"


def test_business_profile_401_forces_token_refresh(monkeypatch):
    gbp_config(monkeypatch)
    tokens = iter(["at-old", "at-new"])
    seen = []

    def reviews_route(call):
        seen.append(call["headers"]["Authorization"])
        if call["headers"]["Authorization"] == "Bearer at-old":
            return 401, {"error": {"code": 401, "status": "UNAUTHENTICATED"}}
        return gbp_pages(call)

    fake = use_google(monkeypatch, [
        ("POST", "oauth2.googleapis.com/token", lambda c: (200, {"access_token": next(tokens), "expires_in": 3600})),
        ("GET", "mybusiness.googleapis.com", reviews_route),
    ])
    assert len(gr.fetch_google_reviews()) == 38
    assert len(fake.find("POST", "oauth2")) == 2
    assert seen[:2] == ["Bearer at-old", "Bearer at-new"]


def test_business_profile_token_expiry_triggers_refresh(monkeypatch, _isolated):
    gbp_config(monkeypatch)
    fake = use_google(monkeypatch, [TOKEN_OK, GBP_OK])
    gr.fetch_google_reviews()
    _isolated.now += gr.CACHE_TTL_SECONDS + 1  # access token (1 h) expired too
    gr.fetch_google_reviews()
    assert len(fake.find("POST", "oauth2")) == 2


def test_business_profile_failure_serves_last_good_cache(monkeypatch, _isolated):
    gbp_config(monkeypatch)
    places_config(monkeypatch)
    fake = use_google(monkeypatch, [TOKEN_OK, GBP_OK, ("GET", "place/details", legacy_route)])
    assert len(gr.fetch_google_reviews()) == 38

    _isolated.now += gr.CACHE_TTL_SECONDS + 1
    fake.routes = [("POST", "oauth2.googleapis.com/token", (400, {"error": "invalid_grant"})),
                   ("GET", "place/details", legacy_route)]
    assert len(gr.fetch_google_reviews()) == 38  # stale but complete beats 5 from Places
    assert not fake.find("GET", "place/details")
    assert "invalid_grant" in gr.google_status()["error"]


def test_business_profile_failure_without_cache_falls_back_to_places(monkeypatch):
    gbp_config(monkeypatch)
    places_config(monkeypatch)
    use_google(monkeypatch, [
        TOKEN_OK,
        ("GET", "mybusiness.googleapis.com", (403, {"error": {"code": 403, "status": "PERMISSION_DENIED",
                                                               "message": "API not enabled / not approved"}})),
        ("GET", "place/details", legacy_route),
    ])
    assert len(gr.fetch_google_reviews()) == 7
    status = gr.google_status()
    assert status["active"] == "places"
    assert gr.fetch_google_summary()["api"] == "places"


def test_everything_failing_returns_none(monkeypatch):
    gbp_config(monkeypatch)
    use_google(monkeypatch, [("POST", "oauth2.googleapis.com/token", (401, {"error": "invalid_client"}))])
    assert gr.fetch_google_reviews() is None
    assert gr.fetch_google_summary() is None


def test_original_comment_variants():
    assert gr.original_comment("Plain text") == "Plain text"
    assert gr.original_comment("(Translated by Google) Hi\n\n(Original)\nHola") == "Hola"
    assert gr.original_comment("Bonjour\n\n(Translated by Google)\nHello") == "Bonjour"
    assert gr.original_comment(None) == ""


def test_plain_ids():
    assert gr._plain_id("accounts/111", "accounts") == "111"
    assert gr._plain_id("111", "accounts") == "111"
    assert gr._plain_id("accounts/111/locations/222", "locations") == "222"


# ───────────────────────────────────────────── /site-reviews endpoints

FRENCH_2020 = [
    "Voyage très bien organisé malgré le contexte. Le timing était respecté à la lettre.",
    "Bon voyage au pays des musées fermés pour cause de Corona, mais un enthousiasme des guides.",
    "Nous gardons le souvenir d'un très beau voyage culturel intelligemment organisé.",
    "Merci pour ce voyage agréable et bien organisé. Le japon est un beau pays.",
]


@pytest.fixture()
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _attach(dbapi_conn, _rec):
        dbapi_conn.execute("ATTACH DATABASE ':memory:' AS we_travel")

    models.Base.metadata.create_all(engine, tables=[
        models.SiteReview.__table__, models.SiteSetting.__table__,
        models.CmsPage.__table__, models.CmsSection.__table__,
    ])
    Session = sessionmaker(bind=engine)
    db = Session()
    # The production rows: four Japan / March 2020 reviews, same entry time.
    entered = datetime(2026, 8, 3, 15, 57, tzinfo=timezone.utc)
    for i, text in enumerate(FRENCH_2020, start=1):
        db.add(models.SiteReview(id=f"m{i}", trip_title="Trip to Japan", month="March", year=2020,
                                 content=text, created_at=entered, sort_order=i, is_active=True))
    db.commit()

    app = FastAPI()
    app.include_router(site_reviews.router, prefix="/site-reviews")

    def _db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_optional_user] = lambda: None
    app.dependency_overrides[require_staff] = lambda: object()
    tc = TestClient(app)
    tc.db = db
    yield tc
    db.close()


def add_manual(db, rid, month, year, text, sort_order):
    db.add(models.SiteReview(id=rid, trip_title="Trip to Finland", month=month, year=year, content=text,
                             sort_order=sort_order, is_active=True))
    db.commit()


def set_order(db, order):
    db.add(models.SiteSetting(key="reviews", value_json=json.dumps({"order": order})))
    db.commit()
    site_settings._cache.clear()


def test_endpoint_without_google_lists_manual_reviews_only(client, monkeypatch):
    fake = use_google(monkeypatch, [])
    body = client.get("/site-reviews").json()
    assert len(body) == 4 and {r["source"] for r in body} == {"manual"}
    assert fake.calls == []
    summary = client.get("/site-reviews/summary").json()
    assert summary["source"] == "none" and summary["total"] is None and summary["api"] is None


def test_endpoint_merges_all_google_reviews_newest_first(client, monkeypatch):
    gbp_config(monkeypatch)
    use_google(monkeypatch, [TOKEN_OK, GBP_OK])
    add_manual(client.db, "m-new", "December", 2026, "A brand new review typed by the admin team.", 5)

    body = client.get("/site-reviews").json()

    assert len(body) == 4 + 1 + 38  # no cap anywhere
    assert body[0]["id"] == "m-new"  # December 2026 > 30 Nov 2026
    assert body[1]["source"] == "google" and body[1]["year"] == 2026 and body[1]["month"] == "November"
    assert body[1]["created_at"].startswith("2026-11-30")
    assert [r["source"] for r in body[-4:]] == ["manual"] * 4  # the 2020 ones come last
    google = [r for r in body if r["source"] == "google"]
    assert len(google) == 38 and all(r["id"].startswith("google-") for r in google)
    dates = [r["created_at"] for r in google]
    assert dates == sorted(dates, reverse=True)

    summary = client.get("/site-reviews/summary").json()
    assert summary["source"] == "google" and summary["total"] == 38 and summary["rating"] == 4.9
    assert summary["api"] == "business_profile"
    assert summary["url"] == "https://www.google.com/maps/search/?api=1&query=Artchitectours"


def test_endpoint_manual_order_setting_respected(client, monkeypatch):
    places_config(monkeypatch)
    use_google(monkeypatch, [("GET", "place/details", legacy_route)])
    add_manual(client.db, "m-new", "December", 2026, "A brand new review typed by the admin team.", 5)
    set_order(client.db, "manual")

    body = client.get("/site-reviews").json()

    assert [r["id"] for r in body[:5]] == ["m1", "m2", "m3", "m4", "m-new"]  # admin's drag order
    google = body[5:]
    assert [r["author_name"] for r in google] == ["Ana", "Ben", "Cid", "Eve", "Hal", "Fay", "Gus"]
    assert all(r["source"] == "google" for r in google)


def test_endpoint_google_duplicate_of_admin_review_shown_once(client, monkeypatch):
    places_config(monkeypatch)
    dup = legacy_review("Mia", ts(2026, 9, 9), FRENCH_2020[2])
    use_google(monkeypatch, [("GET", "place/details",
                              (200, {"status": "OK", "result": {"reviews": [dup], "rating": 5, "user_ratings_total": 1}}))])
    body = client.get("/site-reviews").json()
    assert len(body) == 4
    assert sum(1 for r in body if r["content"] == FRENCH_2020[2]) == 1


def test_age_cutoff_hides_old_reviews_only_when_enough_recent(client, monkeypatch):
    monkeypatch.setattr(settings, "REVIEWS_MAX_AGE_YEARS", 3)
    use_google(monkeypatch, [])
    # Only the 2020 reviews → nothing hidden (never empty the section).
    assert len(client.get("/site-reviews").json()) == 4

    places_config(monkeypatch)
    use_google(monkeypatch, [("GET", "place/details", legacy_route)])
    gr.reset_cache()
    body = client.get("/site-reviews").json()
    years = sorted({r["year"] for r in body})
    assert min(years) >= datetime.now(timezone.utc).year - 3
    assert not [r for r in body if r["source"] == "manual"]  # 2020 ones dropped


def test_summary_falls_back_to_admin_figures(client, monkeypatch):
    use_google(monkeypatch, [])
    page = models.CmsPage(id="p-about", slug="about")
    client.db.add(page)
    client.db.add(models.CmsSection(id="s1", page_id="p-about", section_key="reviews_summary",
                                    title="4,9", subtitle="38 reviews", body="https://g.page/r/xyz/review"))
    client.db.commit()
    summary = client.get("/site-reviews/summary").json()
    assert summary == {"rating": 4.9, "total": 38, "url": "https://g.page/r/xyz/review", "source": "manual", "api": None}


def test_google_status_endpoint(client, monkeypatch):
    places_config(monkeypatch)
    use_google(monkeypatch, [("GET", "place/details", legacy_route)])
    status = client.get("/site-reviews/google-status").json()
    assert status["configured"] == {"business_profile": False, "places": True}
    assert status["active"] == "places" and status["reviews_listed"] == 7 and status["rating_only"] == 1
    assert status["total"] == 38 and status["error"] is None


def test_admin_list_has_no_google_rows(client, monkeypatch):
    places_config(monkeypatch)
    fake = use_google(monkeypatch, [("GET", "place/details", legacy_route)])
    client.app.dependency_overrides[get_optional_user] = lambda: object()
    body = client.get("/site-reviews?include_inactive=true").json()
    assert len(body) == 4 and fake.calls == []

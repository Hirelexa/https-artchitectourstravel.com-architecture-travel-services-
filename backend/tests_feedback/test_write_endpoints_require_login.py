"""Client feedback 27/10 B1 — writes must need an Admin Portal login.

1. Every write route (POST/PUT/PATCH/DELETE) of the monolith either depends on
   a login/staff check or is on the reviewed list of public endpoints below
   (checkout, forms, token links, webhooks, login).
2. Requests without a login are refused (401/403) on a sample of admin write
   endpoints, including the Tours service (guarded by middleware) and
   trip-service admin endpoints.

No database needed: the checks fail before any query.
"""
import os
import sys

import pytest

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from fastapi.routing import APIRoute  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.routing import Mount  # noqa: E402

main = pytest.importorskip("main")

AUTH_DEPS = {"get_current_user", "require_admin", "checker", "require_staff", "staff_for_writes", "require_customer_login",
             "staff_for_admin_api", "staff_read_master_write"}  # cf261126 users

# Reviewed public write endpoints (path prefix match, method).
PUBLIC = [
    ("POST", "/api/v1/auth/"), ("POST", "/we-travel/api/v1/auth/"),
    ("POST", "/we-travel/api/v1/public/"),          # checkout, payment links, participant tasks (token)
    ("POST", "/we-travel/api/v1/mot/public/"),      # Make your own trip quote / checkout
    ("POST", "/we-travel/api/v1/itinerary-docs/"),  # /{id}/feedback and feedback-only PUT handled in the route
    ("PUT", "/we-travel/api/v1/itinerary-docs/"),
    ("POST", "/api/v1/trip/inquiries"), ("POST", "/api/v1/trip/newsletter"), ("POST", "/api/v1/trip/leads/download"),
    ("POST", "/brevo/api/v1/public/"),
    ("POST", "/tours/api/inquiries"),               # tours contact form (rest of tours: middleware)
]
WEBHOOK = "webhook"


def _routes(routes, prefix=""):
    for r in routes:
        if isinstance(r, Mount):
            app = r.app
            inner = getattr(app, "routes", None) or getattr(getattr(app, "app", None), "routes", None)
            if inner:
                yield from _routes(inner, prefix + r.path)
        elif isinstance(r, APIRoute):
            yield prefix, r


def _has_auth(dep) -> bool:
    call = getattr(dep, "call", None)
    if getattr(call, "__name__", "") in AUTH_DEPS:
        return True
    if any(p.name.lower() == "authorization" for p in getattr(dep, "header_params", [])):
        return True
    return any(_has_auth(d) for d in getattr(dep, "dependencies", []))


def test_every_write_route_needs_login_or_is_reviewed_public():
    offenders = []
    for prefix, route in _routes(main.app.routes):
        path = prefix + route.path
        # trip-service routes already carry their "/api/v1/trip" prefix
        path = path.replace("/api/v1/trip/api/v1/trip", "/api/v1/trip", 1)
        if path.startswith("/tours/"):
            continue  # guarded by middleware, see the HTTP test below
        for method in route.methods & {"POST", "PUT", "PATCH", "DELETE"}:
            if WEBHOOK in path or _has_auth(route.dependant):
                continue
            if any(method == m and path.startswith(p) for m, p in PUBLIC):
                continue
            offenders.append(f"{method} {path}")
    assert not offenders, "Write endpoints without a login check:\n" + "\n".join(sorted(offenders))


@pytest.fixture(scope="module")
def client():
    return TestClient(main.app, raise_server_exceptions=False)


@pytest.mark.parametrize("method,path,body", [
    ("PUT", "/we-travel/api/v1/cms/pages/home/sections/catalogue_download", {"image_url": "https://evil.example/x.pdf"}),
    ("POST", "/we-travel/api/v1/cms/pages/home/sections/proposed_trips/items", {"title": "x"}),
    ("POST", "/we-travel/api/v1/library-blocks", {"title": "x"}),
    ("POST", "/we-travel/api/v1/marketing/sms/send", {"to": "+34600000000", "body": "x"}),
    ("POST", "/we-travel/api/v1/site-reviews", {"content": "x"}),
    ("PUT", "/we-travel/api/v1/email-templates/catalogue_download?template_lang=en", {"subject": "x", "bodyHtml": "x"}),
    ("PUT", "/we-travel/api/v1/settings/notifications", {"value": {"teamEmails": ["a@b.c"]}}),
    ("GET", "/we-travel/api/v1/leads", None),
    ("POST", "/tours/api/blog-posts", {"title": "x"}),
    ("PUT", "/tours/api/cms/pages/home/sections/hero", {"title": "x"}),
    ("POST", "/tours/api/uploads/image", None),
    ("PUT", "/api/v1/trip/site-stats", {"countries_visited": "1"}),
    ("GET", "/api/v1/trip/inquiries", None),
])
def test_refused_without_login(client, method, path, body):
    resp = client.request(method, path, json=body) if body is not None else client.request(method, path)
    assert resp.status_code in (401, 403), f"{method} {path} → {resp.status_code} {resp.text[:200]}"


def test_refused_with_spoofed_admin_header(client):
    resp = client.get("/api/v1/trip/inquiries", headers={"X-User-Roles": "admin"})
    assert resp.status_code in (401, 403)


def test_public_tours_contact_form_not_blocked(client):
    resp = client.post("/tours/api/inquiries", json={})
    assert resp.status_code not in (401, 403)

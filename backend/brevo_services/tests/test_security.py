import uuid

from app.tracking_tokens import make_unsubscribe_token
from .conftest import unique_email


def test_unauthenticated_request_rejected(client):
    r = client.get("/api/v1/contacts")
    assert r.status_code in (401, 403)


def test_bad_token_rejected(client):
    r = client.get("/api/v1/contacts", headers={"Authorization": "Bearer not-a-real-token"})
    assert r.status_code == 401


def test_non_admin_cannot_delete_contact(client, user_headers):
    r = client.delete("/api/v1/contacts/some-id", headers=user_headers)
    assert r.status_code == 403


def test_non_admin_cannot_send_campaign(client, user_headers):
    r = client.post("/api/v1/campaigns/some-id/send", headers=user_headers)
    assert r.status_code == 403


def test_non_admin_cannot_bulk_export(client, user_headers):
    r = client.get("/api/v1/contacts/export", headers=user_headers)
    assert r.status_code == 403


def test_invalid_unsubscribe_token_rejected(client):
    r = client.get("/api/v1/public/unsubscribe/not-a-real-token")
    assert r.status_code == 400


def test_valid_unsubscribe_token_actually_unsubscribes(client, admin_headers):
    email = unique_email("unsub")
    contact = client.post("/api/v1/contacts", json={"email": email, "status": "subscribed"}, headers=admin_headers).json()
    token = make_unsubscribe_token(contact["id"])

    r = client.get(f"/api/v1/public/unsubscribe/{token}")
    assert r.status_code == 200

    updated = client.get(f"/api/v1/contacts/{contact['id']}", headers=admin_headers).json()
    assert updated["status"] == "unsubscribed"


def test_unsubscribe_token_cannot_be_reused_for_a_different_contact(client, admin_headers):
    """A token minted for one contact must not unsubscribe a different one —
    proves the token is bound to a specific contact id, not just "a valid
    signature", which would let anyone unsubscribe any contact."""
    victim = client.post("/api/v1/contacts", json={"email": unique_email("victim"), "status": "subscribed"}, headers=admin_headers).json()
    forged_token = make_unsubscribe_token("not-the-victims-id")

    client.get(f"/api/v1/public/unsubscribe/{forged_token}")  # either 404s or unsubscribes a nonexistent contact

    unchanged = client.get(f"/api/v1/contacts/{victim['id']}", headers=admin_headers).json()
    assert unchanged["status"] == "subscribed"


def test_form_submit_rate_limited(client):
    fake_form_id = str(uuid.uuid4())
    # Exhaust the limit against a nonexistent form — each call still counts
    # against the rate limiter (which runs before the 404 form-lookup),
    # proving the limiter itself is enforced regardless of what's behind it.
    last_status = None
    for _ in range(10):
        r = client.post(f"/api/v1/public/forms/{fake_form_id}/submit", json={"data": {"email": "x@example-test.invalid"}})
        last_status = r.status_code
    assert last_status == 429

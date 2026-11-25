import uuid


def _list_with_no_members(client, admin_headers):
    return client.post("/api/v1/contacts/lists", json={"name": f"Campaign List {uuid.uuid4().hex[:6]}"}, headers=admin_headers).json()


def test_create_campaign_draft(client, admin_headers):
    lst = _list_with_no_members(client, admin_headers)
    r = client.post("/api/v1/campaigns", json={
        "name": "Draft campaign", "list_id": lst["id"], "subject": "Hi", "content": "<p>Hello</p>",
    }, headers=admin_headers)
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "draft"
    assert body["recipient_count"] == 0


def test_campaign_requires_list_or_segment(client, admin_headers):
    r = client.post("/api/v1/campaigns", json={"name": "No target", "subject": "Hi", "content": "x"}, headers=admin_headers)
    assert r.status_code == 400


def test_schedule_then_cancel(client, admin_headers):
    lst = _list_with_no_members(client, admin_headers)
    campaign = client.post("/api/v1/campaigns", json={
        "name": "Scheduled campaign", "list_id": lst["id"], "subject": "Hi", "content": "<p>x</p>",
    }, headers=admin_headers).json()

    r = client.post(f"/api/v1/campaigns/{campaign['id']}/schedule",
                     json={"scheduled_at": "2099-01-01T00:00:00Z"}, headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "scheduled"

    r2 = client.post(f"/api/v1/campaigns/{campaign['id']}/cancel", headers=admin_headers)
    assert r2.status_code == 200
    assert r2.json()["status"] == "cancelled"

    # A cancelled campaign can no longer be sent.
    r3 = client.post(f"/api/v1/campaigns/{campaign['id']}/send", headers=admin_headers)
    assert r3.status_code == 400


def test_send_empty_list_is_refused(client, admin_headers):
    """cf261126: sending to an audience with nobody who agreed to receive
    marketing is refused with a clear 400 (it used to "succeed" and report
    the campaign as sent to 0 people)."""
    lst = _list_with_no_members(client, admin_headers)
    campaign = client.post("/api/v1/campaigns", json={
        "name": "Empty send", "list_id": lst["id"], "subject": "Hi", "content": "<p>x</p>",
    }, headers=admin_headers).json()

    r = client.post(f"/api/v1/campaigns/{campaign['id']}/send", headers=admin_headers)
    assert r.status_code == 400
    assert "no contacts who agreed to receive marketing" in r.json()["detail"]

    fetched = client.get(f"/api/v1/campaigns/{campaign['id']}", headers=admin_headers).json()
    assert fetched["status"] == "draft"
    assert fetched["sent_count"] == 0
    assert fetched["failed_count"] == 0


def test_campaign_requires_template_or_body(client, admin_headers):
    lst = _list_with_no_members(client, admin_headers)
    r = client.post("/api/v1/campaigns", json={
        "name": "No body", "list_id": lst["id"], "subject": "Hi", "content": "   ",
    }, headers=admin_headers)
    assert r.status_code == 400


def test_duplicate_copies_sender_and_preview(client, admin_headers):
    lst = _list_with_no_members(client, admin_headers)
    campaign = client.post("/api/v1/campaigns", json={
        "name": "Original", "list_id": lst["id"], "subject": "Hi", "content": "<p>x</p>",
        "sender_name": "Team", "sender_email": "team@example-test.invalid",
        "reply_to_email": "reply@example-test.invalid", "preview_text": "Preview",
    }, headers=admin_headers).json()
    r = client.post(f"/api/v1/campaigns/{campaign['id']}/duplicate", headers=admin_headers)
    assert r.status_code == 201
    copy = r.json()
    for field in ("list_id", "segment_id", "sender_name", "sender_email", "reply_to_email", "preview_text", "content"):
        assert copy[field] == campaign[field]


def test_personalize_is_space_tolerant_and_uses_attributes():
    from types import SimpleNamespace
    from app.services import personalize
    contact = SimpleNamespace(
        first_name="Ana", last_name="Ruiz", email="ana@example-test.invalid", phone=None,
        country=None, language="es", attributes={"city": "Barcelona", "interests": ["Tours", "Trips"]},
    )
    out = personalize("Hi {{ first_name }} {{last_name}} from {{ city }} ({{ interests }}) {{ country }} {{ nope }}",
                      contact, blank_unknown=True)
    assert out == "Hi Ana Ruiz from Barcelona (Tours, Trips)  "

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


def test_send_empty_list_completes_with_zero_sent(client, admin_headers):
    """No fabricated numbers: a campaign to an empty list sends to 0 people,
    not a plausible-looking fake count (plan Steps 8/9)."""
    lst = _list_with_no_members(client, admin_headers)
    campaign = client.post("/api/v1/campaigns", json={
        "name": "Empty send", "list_id": lst["id"], "subject": "Hi", "content": "<p>x</p>",
    }, headers=admin_headers).json()

    r = client.post(f"/api/v1/campaigns/{campaign['id']}/send", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "sending"

    fetched = client.get(f"/api/v1/campaigns/{campaign['id']}", headers=admin_headers).json()
    assert fetched["status"] in ("sending", "sent")
    if fetched["status"] == "sent":
        assert fetched["sent_count"] == 0
        assert fetched["open_count"] == 0
        assert fetched["click_count"] == 0

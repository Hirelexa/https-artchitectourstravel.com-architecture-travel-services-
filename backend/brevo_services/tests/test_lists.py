import uuid

from .conftest import unique_email


def _make_contact(client, admin_headers, email=None):
    return client.post("/api/v1/contacts", json={"email": email or unique_email("list")}, headers=admin_headers).json()


def test_create_and_archive_list(client, admin_headers):
    name = f"Test List {uuid.uuid4().hex[:6]}"
    created = client.post("/api/v1/contacts/lists", json={"name": name}, headers=admin_headers).json()
    assert created["archived_at"] is None

    r = client.post(f"/api/v1/contacts/lists/{created['id']}/archive", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["archived_at"] is not None

    # Archived lists are excluded by default.
    default_view = client.get("/api/v1/contacts/lists", headers=admin_headers).json()
    assert created["id"] not in [l["id"] for l in default_view]

    with_archived = client.get("/api/v1/contacts/lists", params={"include_archived": True}, headers=admin_headers).json()
    assert created["id"] in [l["id"] for l in with_archived]


def test_add_and_remove_member(client, admin_headers):
    lst = client.post("/api/v1/contacts/lists", json={"name": f"Members {uuid.uuid4().hex[:6]}"}, headers=admin_headers).json()
    contact = _make_contact(client, admin_headers)

    r = client.post(f"/api/v1/contacts/lists/{lst['id']}/members/{contact['id']}", headers=admin_headers)
    assert r.status_code == 204

    events = client.get(f"/api/v1/contacts/lists/{lst['id']}/membership-events", headers=admin_headers).json()
    assert any(e["contact_id"] == contact["id"] and e["action"] == "added" for e in events)

    r = client.delete(f"/api/v1/contacts/lists/{lst['id']}/members/{contact['id']}", headers=admin_headers)
    assert r.status_code == 204

    events = client.get(f"/api/v1/contacts/lists/{lst['id']}/membership-events", headers=admin_headers).json()
    assert any(e["contact_id"] == contact["id"] and e["action"] == "removed" for e in events)


def test_bulk_add_and_remove(client, admin_headers):
    lst = client.post("/api/v1/contacts/lists", json={"name": f"Bulk {uuid.uuid4().hex[:6]}"}, headers=admin_headers).json()
    contacts = [_make_contact(client, admin_headers) for _ in range(3)]
    ids = [c["id"] for c in contacts]

    r = client.post(f"/api/v1/contacts/lists/{lst['id']}/members/bulk", json={"contact_ids": ids}, headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["added"] == 3

    # Re-adding the same set should now all be skips.
    r2 = client.post(f"/api/v1/contacts/lists/{lst['id']}/members/bulk", json={"contact_ids": ids}, headers=admin_headers)
    assert r2.json() == {"added": 0, "skipped": 3}

    r3 = client.request("DELETE", f"/api/v1/contacts/lists/{lst['id']}/members/bulk", json={"contact_ids": ids}, headers=admin_headers)
    assert r3.status_code == 200
    assert r3.json()["added"] == 3  # "added" field doubles as "affected count" for the remove endpoint too

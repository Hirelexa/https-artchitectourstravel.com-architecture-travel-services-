from .conftest import unique_email


def test_create_contact(client, admin_headers):
    email = unique_email("create")
    r = client.post("/api/v1/contacts", json={"email": email, "first_name": "Ada"}, headers=admin_headers)
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == email
    assert body["first_name"] == "Ada"


def test_create_contact_duplicate_email_rejected(client, admin_headers):
    email = unique_email("dup")
    r1 = client.post("/api/v1/contacts", json={"email": email}, headers=admin_headers)
    assert r1.status_code == 201
    r2 = client.post("/api/v1/contacts", json={"email": email}, headers=admin_headers)
    assert r2.status_code == 400


def test_update_contact(client, admin_headers):
    email = unique_email("update")
    created = client.post("/api/v1/contacts", json={"email": email, "first_name": "Before"}, headers=admin_headers).json()
    r = client.put(f"/api/v1/contacts/{created['id']}", json={"first_name": "After"}, headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["first_name"] == "After"


def test_search_contacts_by_email(client, admin_headers):
    email = unique_email("findme")
    client.post("/api/v1/contacts", json={"email": email, "first_name": "Findable"}, headers=admin_headers)
    r = client.get("/api/v1/contacts", params={"search": "findme"}, headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert any(c["email"] == email for c in body["items"])


def test_pagination_respects_limit(client, admin_headers):
    for _ in range(3):
        client.post("/api/v1/contacts", json={"email": unique_email("page")}, headers=admin_headers)
    r = client.get("/api/v1/contacts", params={"limit": 2, "skip": 0}, headers=admin_headers)
    assert r.status_code == 200
    assert len(r.json()["items"]) <= 2


def test_get_contact_not_found(client, admin_headers):
    r = client.get("/api/v1/contacts/does-not-exist", headers=admin_headers)
    assert r.status_code == 404


def test_delete_contact_requires_admin(client, user_headers):
    r = client.delete("/api/v1/contacts/some-id", headers=user_headers)
    assert r.status_code == 403


def test_export_contacts_csv(client, admin_headers):
    email = unique_email("export")
    client.post("/api/v1/contacts", json={"email": email}, headers=admin_headers)
    r = client.get("/api/v1/contacts/export", headers=admin_headers)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "email" in r.text.splitlines()[0]

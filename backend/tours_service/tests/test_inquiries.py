def test_create_inquiry_valid(client):
    payload = {
        "formType": "contact",
        "name": "Jane Doe",
        "email": "jane@example.com",
        "message": "Hello there",
    }
    r = client.post("/api/inquiries", json=payload)
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "received"
    assert "id" in body
    assert "createdAt" in body


def test_create_inquiry_missing_required_fields(client):
    r = client.post("/api/inquiries", json={"name": "Jane"})
    assert r.status_code == 400
    body = r.json()
    assert body["error"] == "Validation failed"
    assert "email" in body["fields"]
    assert "message" in body["fields"]
    assert "formType" in body["fields"]


def test_create_inquiry_invalid_email(client):
    r = client.post(
        "/api/inquiries",
        json={"formType": "contact", "name": "Jane", "email": "not-an-email", "message": "hi"},
    )
    assert r.status_code == 400
    assert "email" in r.json()["fields"]


def test_create_inquiry_invalid_form_type(client):
    r = client.post(
        "/api/inquiries",
        json={"formType": "bogus", "name": "Jane", "email": "jane@example.com", "message": "hi"},
    )
    assert r.status_code == 400


def test_inquiry_rate_limit(client):
    payload = {"formType": "contact", "name": "Jane", "email": "jane@example.com", "message": "hi"}
    for _ in range(5):
        r = client.post("/api/inquiries", json=payload)
        assert r.status_code == 201
    r = client.post("/api/inquiries", json=payload)
    assert r.status_code == 429
    assert r.json()["error"] == "Too many requests, please try again later"

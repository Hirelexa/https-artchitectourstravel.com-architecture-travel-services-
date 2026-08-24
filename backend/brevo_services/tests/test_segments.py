import uuid

from .conftest import unique_email


def _contact(client, admin_headers, **kwargs):
    payload = {"email": unique_email("seg"), **kwargs}
    return client.post("/api/v1/contacts", json=payload, headers=admin_headers).json()


def test_simple_condition_segment(client, admin_headers):
    email = unique_email("fr")
    client.post("/api/v1/contacts", json={"email": email, "language": "fr"}, headers=admin_headers)

    seg = client.post("/api/v1/segments", json={
        "name": f"French speakers {uuid.uuid4().hex[:6]}",
        "category": "demographics",
        "criteria": {"match": "all", "conditions": [{"field": "language", "operator": "equals", "value": "fr"}]},
    }, headers=admin_headers).json()

    contacts = client.get(f"/api/v1/segments/{seg['id']}/contacts", headers=admin_headers).json()
    assert any(c["email"] == email for c in contacts)


def test_and_condition_excludes_partial_matches(client, admin_headers):
    match_email = unique_email("and-match")
    partial_email = unique_email("and-partial")
    client.post("/api/v1/contacts", json={"email": match_email, "language": "es", "country": "Spain"}, headers=admin_headers)
    client.post("/api/v1/contacts", json={"email": partial_email, "language": "es", "country": "Portugal"}, headers=admin_headers)

    seg = client.post("/api/v1/segments", json={
        "name": f"AND test {uuid.uuid4().hex[:6]}",
        "category": "demographics",
        "criteria": {"match": "all", "conditions": [
            {"field": "language", "operator": "equals", "value": "es"},
            {"field": "country", "operator": "equals", "value": "Spain"},
        ]},
    }, headers=admin_headers).json()

    emails = {c["email"] for c in client.get(f"/api/v1/segments/{seg['id']}/contacts", headers=admin_headers).json()}
    assert match_email in emails
    assert partial_email not in emails


def test_or_condition_includes_either_match(client, admin_headers):
    a_email = unique_email("or-a")
    b_email = unique_email("or-b")
    client.post("/api/v1/contacts", json={"email": a_email, "country": "Portugal"}, headers=admin_headers)
    client.post("/api/v1/contacts", json={"email": b_email, "country": "Spain"}, headers=admin_headers)

    seg = client.post("/api/v1/segments", json={
        "name": f"OR test {uuid.uuid4().hex[:6]}",
        "category": "demographics",
        "criteria": {"match": "any", "conditions": [
            {"field": "country", "operator": "equals", "value": "Portugal"},
            {"field": "country", "operator": "equals", "value": "Spain"},
        ]},
    }, headers=admin_headers).json()

    emails = {c["email"] for c in client.get(f"/api/v1/segments/{seg['id']}/contacts", headers=admin_headers).json()}
    assert a_email in emails
    assert b_email in emails


def test_invalid_field_rejected_at_write_time(client, admin_headers):
    r = client.post("/api/v1/segments", json={
        "name": "Bad segment",
        "category": "demographics",
        "criteria": {"conditions": [{"field": "not_a_real_field", "operator": "equals", "value": "x"}]},
    }, headers=admin_headers)
    assert r.status_code == 422


def test_segment_fields_endpoint_lists_real_allowlist(client, admin_headers):
    r = client.get("/api/v1/segments/fields", headers=admin_headers)
    assert r.status_code == 200
    assert "language" in r.json()

def test_list_destinations(client):
    r = client.get("/api/destinations")
    assert r.status_code == 200
    body = r.json()
    assert body["meta"]["total"] == 96
    assert len(body["data"]) == 96


def test_search_by_name(client):
    r = client.get("/api/destinations", params={"q": "cope"})
    assert r.status_code == 200
    slugs = [d["slug"] for d in r.json()["data"]]
    assert slugs == ["copenhagen"]


def test_filter_by_region(client):
    r = client.get("/api/destinations", params={"region": "Europe"})
    assert r.json()["meta"]["total"] == 48


def test_filter_by_country(client):
    r = client.get("/api/destinations", params={"country": "Denmark"})
    data = r.json()["data"]
    assert len(data) == 1
    assert data[0]["slug"] == "copenhagen"


def test_slugs_filter(client):
    r = client.get("/api/destinations", params={"slugs": "tokyo,doha"})
    slugs = {d["slug"] for d in r.json()["data"]}
    assert slugs == {"tokyo", "doha"}


def test_exclude(client):
    r = client.get("/api/destinations", params={"exclude": "tokyo", "limit": 200})
    slugs = {d["slug"] for d in r.json()["data"]}
    assert "tokyo" not in slugs


def test_pagination(client):
    r = client.get("/api/destinations", params={"limit": 10, "page": 2})
    body = r.json()
    assert len(body["data"]) == 10
    assert body["meta"]["page"] == 2
    assert body["meta"]["limit"] == 10
    assert body["meta"]["total"] == 96


def test_get_destination_by_slug(client):
    r = client.get("/api/destinations/copenhagen")
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "Copenhagen"
    assert body["country"] == "Denmark"
    assert body["continent"] == "Europe"
    assert "World Capital of Architecture" in body["description"]


def test_get_destination_404(client):
    r = client.get("/api/destinations/nowhere")
    assert r.status_code == 404
    assert r.json() == {"error": "Destination not found"}


def test_regions(client):
    r = client.get("/api/destinations/regions")
    assert r.status_code == 200
    regions = {row["region"]: row["count"] for row in r.json()["data"]}
    assert regions == {
        "Africa": 1,
        "Asia": 12,
        "Europe": 48,
        "Middle East": 4,
        "North & Central America": 14,
        "Oceania": 1,
        "South America": 16,
    }

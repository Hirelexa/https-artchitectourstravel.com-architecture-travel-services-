def test_list_tours(client):
    r = client.get("/api/tours")
    assert r.status_code == 200
    assert r.json()["meta"]["total"] == 3


def test_filter_by_city(client):
    r = client.get("/api/tours", params={"city": "Abu Dhabi"})
    data = r.json()["data"]
    assert len(data) == 1
    assert data[0]["slug"] == "abu-dhabi-city-tour"


def test_slugs_filter(client):
    r = client.get("/api/tours", params={"slugs": "dubai-city-tour,dubai-vertical-city-tour"})
    slugs = {t["slug"] for t in r.json()["data"]}
    assert slugs == {"dubai-city-tour", "dubai-vertical-city-tour"}


def test_get_tour_detail(client):
    r = client.get("/api/tours/dubai-vertical-city-tour")
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "Dubai – An Elevated Tour of the Vertical City"
    assert len(body["gallery"]) == 6
    assert len(body["meta"]) == 4
    assert len(body["description"]) == 7
    assert set(body["relatedSlugs"]) == {"dubai-city-tour", "abu-dhabi-city-tour"}


def test_get_tour_404(client):
    r = client.get("/api/tours/nope")
    assert r.status_code == 404
    assert r.json() == {"error": "Tour not found"}

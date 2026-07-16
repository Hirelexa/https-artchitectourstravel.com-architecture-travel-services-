def test_tour_packages(client):
    r = client.get("/api/tour-packages")
    assert r.status_code == 200
    durations = [p["duration"] for p in r.json()["data"]]
    assert durations == ["4H", "8H", "2D", "3D"]


def test_reviews_all(client):
    r = client.get("/api/reviews")
    assert r.status_code == 200
    assert r.json()["meta"]["total"] == 6


def test_reviews_context_filter(client):
    r = client.get("/api/reviews", params={"context": "study-trip"})
    data = r.json()["data"]
    assert len(data) == 1
    assert "Study trip" in data[0]["context"]


def test_testimonials_tag_filter(client):
    r = client.get("/api/testimonials", params={"tag": "events"})
    data = r.json()["data"]
    assert len(data) == 4
    assert all(item["tag"] == "events" for item in data)


def test_testimonials_invalid_tag_returns_empty(client):
    r = client.get("/api/testimonials", params={"tag": "bogus"})
    assert r.status_code == 200
    assert r.json()["data"] == []


def test_blog_posts(client):
    r = client.get("/api/blog-posts")
    assert r.status_code == 200
    assert r.json()["meta"]["total"] == 6


def test_blog_posts_tag_filter(client):
    r = client.get("/api/blog-posts", params={"tag": "History"})
    data = r.json()["data"]
    assert len(data) == 1
    assert data[0]["tag"] == "History"
    assert "Alvar Aalto" in data[0]["title"]


def test_news(client):
    r = client.get("/api/news")
    assert r.status_code == 200
    assert len(r.json()["data"]) == 3


def test_news_limit(client):
    r = client.get("/api/news", params={"limit": 1})
    assert len(r.json()["data"]) == 1


def test_events_info(client):
    r = client.get("/api/events-info")
    assert r.status_code == 200
    body = r.json()
    assert len(body["categories"]) == 4
    assert len(body["offer"]) == 6
    assert len(body["process"]) == 5
    assert body["process"][0]["step"] == "01"


def test_stats(client):
    r = client.get("/api/stats")
    assert r.status_code == 200
    assert r.json() == {
        "collaborators": 80,
        "cities": 90,
        "countries": 50,
        "personsPerYear": 20000,
        "clients": 200,
    }

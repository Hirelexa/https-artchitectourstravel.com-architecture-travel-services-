def test_upload_image_endpoint(client, monkeypatch):
    monkeypatch.setattr(
        "app.app.crud.upload_image",
        lambda content, filename: "https://res.cloudinary.com/fake/image/upload/test.png",
    )
    files = {"file": ("test.png", b"fake-image-bytes", "image/png")}
    r = client.post("/api/uploads/image", files=files)
    assert r.status_code == 200
    assert r.json() == {"url": "https://res.cloudinary.com/fake/image/upload/test.png"}

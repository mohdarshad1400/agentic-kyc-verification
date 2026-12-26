def test_health_returns_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"]


def test_request_id_is_echoed(client):
    response = client.get("/health", headers={"x-request-id": "kyc-123"})
    assert response.headers["x-request-id"] == "kyc-123"


def test_request_id_is_generated_when_missing(client):
    response = client.get("/health")
    assert len(response.headers["x-request-id"]) == 32

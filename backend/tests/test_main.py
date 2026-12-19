from fastapi.testclient import TestClient
from src.app.main import app

client = TestClient(app)

def test_root():
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {"Hello": "World"}


def test_server_root_path_is_used_for_docs_and_openapi(monkeypatch):
    monkeypatch.setattr(app, "servers", [])
    monkeypatch.setattr(app, "openapi_schema", None)
    proxy_client = TestClient(app, root_path="/external")

    assert proxy_client.get("/").json() == {"Hello": "World"}

    response = proxy_client.get("/docs")
    assert response.status_code == 200
    assert "/external/openapi.json" in response.text

    response = proxy_client.get("/openapi.json")
    assert response.status_code == 200
    assert {"url": "/external"} in response.json()["servers"]


def test_healthcheck():
    response = client.get("/health")
    assert isinstance(response.json(), dict)
    assert "status" in response.json()

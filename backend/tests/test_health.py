from fastapi.testclient import TestClient

from app.core.version import APP_VERSION
from app.main import app

client = TestClient(app)


def test_health_endpoint() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "kairo-api"
    assert payload["version"] == APP_VERSION
    assert payload["version"] == "0.10.0"
    assert isinstance(payload["supabase_configured"], bool)

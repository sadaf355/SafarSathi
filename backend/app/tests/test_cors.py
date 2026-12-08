from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app

client = TestClient(app)


def test_regex_is_off_by_default():
    assert Settings(_env_file=None).cors_origin_regex is None


def test_arbitrary_vercel_origin_is_not_allowed():
    response = client.get("/api/health", headers={"Origin": "https://attacker-app.vercel.app"})
    assert "access-control-allow-origin" not in response.headers


def test_configured_origin_is_allowed():
    response = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"

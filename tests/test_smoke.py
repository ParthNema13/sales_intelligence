"""Smoke tests that need no running MongoDB (DB dependency is stubbed)."""
import os

os.environ.setdefault("JWT_SECRET_KEY", "test-secret-test-secret-test-secret-0123456789")

import pytest
from fastapi.testclient import TestClient

from app.auth import service
from app.database import get_db
from app.main import app

client = TestClient(app)  # not used as a context manager: lifespan (Mongo) is skipped


@pytest.fixture(autouse=True)
def _stub_db():
    """These tests need no MongoDB; stub the dependency and always clean up."""
    app.dependency_overrides[get_db] = lambda: None
    yield
    app.dependency_overrides.pop(get_db, None)
    client.cookies.clear()


def test_password_hash_roundtrip():
    h = service.hash_password("correct horse")
    assert service.verify_password(h, "correct horse")
    assert not service.verify_password(h, "wrong")


def test_token_roundtrip_and_tamper():
    token, csrf = service.create_access_token("abc")
    payload = service.decode_access_token(token)
    assert payload["sub"] == "abc" and payload["csrf"] == csrf
    assert service.decode_access_token(token + "x") is None


def test_protected_api_requires_auth_with_uniform_error():
    r = client.get("/api/auth/me")
    assert r.status_code == 401
    assert r.json()["error"]["message"] == "Not authenticated"
    assert client.get("/api/dashboard").status_code == 401


def test_validation_errors_are_uniform():
    r = client.post("/api/auth/register", json={"email": "nope"})
    assert r.status_code == 422
    assert "message" in r.json()["error"]


def test_csrf_required_on_writes():
    token, _ = service.create_access_token("507f1f77bcf86cd799439011")
    client.cookies.set("access_token", token)
    r = client.post("/api/customers/507f1f77bcf86cd799439011/general-research", json={})
    assert r.status_code == 403 and r.json()["error"]["message"] == "CSRF validation failed"


def test_page_guards():
    assert client.get("/dashboard", follow_redirects=False).headers["location"] == "/login"
    assert client.get("/login").status_code == 200
    token, _ = service.create_access_token("507f1f77bcf86cd799439011")
    client.cookies.set("access_token", token)
    assert client.get("/login", follow_redirects=False).headers["location"] == "/dashboard"
    assert client.get("/dashboard").status_code == 200
    client.cookies.clear()


def test_static_assets_and_headers():
    r = client.get("/css/styles.css")
    assert r.status_code == 200 and "JetBrains Mono" in r.text
    assert client.get("/js/api.js").status_code == 200
    assert "frame-ancestors 'none'" in client.get("/login").headers["content-security-policy"]

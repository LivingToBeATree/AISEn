"""Tests for `service.admin.auth` and the admin login/logout/me endpoints."""

import pytest
from fastapi.testclient import TestClient

from service.admin import auth
from service.admin.auth import SESSION_COOKIE, hash_password, verify_password


@pytest.fixture
def admin_env(monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password("rahasia-kuat"))
    auth.sessions.clear()
    auth.login_limiter.reset()
    yield
    auth.sessions.clear()
    auth.login_limiter.reset()


@pytest.fixture
def client(admin_env):
    from service.main import app

    return TestClient(app)


def test_hash_password_roundtrip():
    stored = hash_password("secret")
    assert stored.startswith("scrypt$")
    assert verify_password("secret", stored) is True
    assert verify_password("wrong", stored) is False
    assert verify_password("secret", "not-a-hash") is False


def test_admin_disabled_fails_closed(monkeypatch):
    monkeypatch.delenv("ADMIN_USERNAME", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD_HASH", raising=False)
    from service.main import app

    client = TestClient(app)
    assert client.post(
        "/api/v1/admin/login", json={"username": "admin", "password": "x"}
    ).status_code == 503
    assert client.get("/api/v1/admin/me").status_code == 503


def test_login_sets_cookie_and_me_logout(client):
    r = client.post(
        "/api/v1/admin/login",
        json={"username": "admin", "password": "rahasia-kuat"},
    )
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "username": "admin"}
    cookie = r.cookies.get(SESSION_COOKIE)
    assert cookie
    set_cookie = r.headers["set-cookie"]
    assert "HttpOnly" in set_cookie
    assert "samesite=strict" in set_cookie.lower()

    assert client.get("/api/v1/admin/me").json() == {"username": "admin"}

    r = client.post("/api/v1/admin/logout")
    assert r.status_code == 200
    assert client.get("/api/v1/admin/me").status_code == 401


def test_wrong_credentials_return_jsonapi_error(client):
    r = client.post(
        "/api/v1/admin/login",
        json={"username": "admin", "password": "salah"},
    )
    assert r.status_code == 401
    body = r.json()
    assert body["errors"][0]["code"] == "invalid_credentials"
    assert body["errors"][0]["meta"]["request_id"]
    assert SESSION_COOKIE not in r.cookies


def test_unauthenticated_admin_access(client):
    r = client.get("/api/v1/admin/me")
    assert r.status_code == 401
    assert r.json()["errors"][0]["code"] == "unauthorized"


def test_login_is_rate_limited(client):
    for _ in range(auth.LOGIN_LIMIT_PER_MINUTE):
        r = client.post(
            "/api/v1/admin/login",
            json={"username": "admin", "password": "salah"},
        )
        assert r.status_code == 401
    r = client.post(
        "/api/v1/admin/login",
        json={"username": "admin", "password": "salah"},
    )
    assert r.status_code == 429
    assert r.headers["Retry-After"]


def test_foreign_origin_is_rejected(client):
    r = client.post(
        "/api/v1/admin/login",
        json={"username": "admin", "password": "rahasia-kuat"},
        headers={"Origin": "https://evil.example"},
    )
    assert r.status_code == 403
    assert r.json()["errors"][0]["code"] == "origin_not_allowed"

    # A spoofable X-Forwarded-Host must never widen the Origin allowlist.
    r = client.post(
        "/api/v1/admin/login",
        json={"username": "admin", "password": "rahasia-kuat"},
        headers={
            "Origin": "https://evil.example",
            "X-Forwarded-Host": "evil.example",
            "X-Forwarded-Proto": "https",
        },
    )
    assert r.status_code == 403


def test_malformed_password_hash_fails_closed(monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", "not-a-scrypt-hash")
    from service.main import app

    client = TestClient(app)
    assert client.post(
        "/api/v1/admin/login",
        json={"username": "admin", "password": "rahasia-kuat"},
    ).status_code == 503
    assert client.get("/api/v1/admin/me").status_code == 503


def test_cookie_secure_behind_tls_proxy(client, monkeypatch):
    r = client.post(
        "/api/v1/admin/login",
        json={"username": "admin", "password": "rahasia-kuat"},
        headers={"X-Forwarded-Proto": "https"},
    )
    assert r.status_code == 200
    assert "Secure" in r.headers["set-cookie"]

    monkeypatch.setenv("ADMIN_COOKIE_SECURE", "1")
    r = client.post(
        "/api/v1/admin/login",
        json={"username": "admin", "password": "rahasia-kuat"},
    )
    assert r.status_code == 200
    assert "Secure" in r.headers["set-cookie"]


def test_expired_session_is_pruned_on_lookup(client, monkeypatch):
    monkeypatch.setattr(auth, "SESSION_TTL_SECONDS", -1)
    r = client.post(
        "/api/v1/admin/login",
        json={"username": "admin", "password": "rahasia-kuat"},
    )
    assert r.status_code == 200
    assert client.get("/api/v1/admin/me").status_code == 401

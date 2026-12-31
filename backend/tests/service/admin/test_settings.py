"""Tests for the admin settings catalog, overrides, and safe-live edits."""

import dataclasses
import json

import pytest
from fastapi.testclient import TestClient

from common import config
from service.admin import auth, overrides, runtime
from service.admin.auth import hash_password
from tests.support.service_fakes import make_client

__all__ = ["make_client"]


@pytest.fixture
def admin_client(monkeypatch, tmp_path):
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password("rahasia-kuat"))
    monkeypatch.setattr(
        config,
        "SETTINGS",
        dataclasses.replace(config.SETTINGS, temp_dir=str(tmp_path / "temp")),
    )
    auth.sessions.clear()
    auth.login_limiter.reset()
    runtime.refresh()
    from service.main import app

    client = TestClient(app)
    r = client.post(
        "/api/v1/admin/login",
        json={"username": "admin", "password": "rahasia-kuat"},
    )
    assert r.status_code == 200
    yield client
    auth.sessions.clear()
    auth.login_limiter.reset()
    runtime.refresh()


def _put(client, key, value):
    return client.put("/api/v1/admin/settings", json={"key": key, "value": value})


def test_catalog_is_single_source_of_guidance(admin_client):
    r = admin_client.get("/api/v1/admin/catalog")
    assert r.status_code == 200
    body = r.json()
    assert body["risk_levels"] == {
        "safe_live": "Aman langsung",
        "restart_required": "Butuh restart",
        "rebuild_index": "Butuh rebuild index",
        "destructive": "Berat / merusak",
    }
    assert {"Aman langsung", "Butuh restart", "Butuh rebuild index", "Berat / merusak"} <= {
        item["risk_label"] for item in body["settings"] + body["actions"]
    }
    for spec in body["settings"] + body["actions"]:
        assert spec["label"] and spec["description"] and spec["effect"]
        assert spec["risk"] in body["risk_levels"]
    assert {a["key"] for a in body["actions"]} == {
        "run_ingest", "rebuild_index", "delete_data"
    }
    assert all(a["risk"] == "destructive" and a["confirm_phrase"] for a in body["actions"])


def test_get_settings_never_exposes_secrets(admin_client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "super-rahasia-123")
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "https://hook.example/secret")
    body = admin_client.get("/api/v1/admin/settings").json()["settings"]
    assert body["GEMINI_API_KEY"] == {
        "configured": True, "source": "env", "apply_mode": "restart_required"
    }
    assert body["ALERT_WEBHOOK_URL"]["configured"] is True
    assert "value" not in body["GEMINI_API_KEY"]
    assert "value" not in body["ALERT_WEBHOOK_URL"]
    assert "super-rahasia-123" not in json.dumps(body)

    monkeypatch.delenv("GEMINI_API_KEY")
    body = admin_client.get("/api/v1/admin/settings").json()["settings"]
    assert body["GEMINI_API_KEY"]["configured"] is False


def test_safe_live_edit_applies_immediately(admin_client):
    r = _put(admin_client, "THRESHOLD_DEFAULT", 0.45)
    assert r.status_code == 200
    assert r.json()["applied"] is True
    assert runtime.runtime_settings().threshold_default == 0.45
    assert admin_client.get("/api/v1/admin/settings").json()["settings"]["THRESHOLD_DEFAULT"] == {
        "value": 0.45, "source": "override", "apply_mode": "safe_live"
    }

    client = make_client([0.1])
    res = client.get("/api/v1/journals", params={"filter[q]": "kemiskinan"})
    assert res.status_code == 200
    assert res.json()["meta"]["threshold"] == 0.45


def test_summary_enabled_toggle_is_live(admin_client):
    client = make_client([0.1])
    assert client.get("/api/v1/journals", params={"filter[q]": "x"}).json()["meta"]["status"] == "full"

    assert _put(admin_client, "SUMMARY_ENABLED", False).status_code == 200
    assert runtime.runtime_settings().summary_enabled is False
    meta = client.get("/api/v1/journals", params={"filter[q]": "x"}).json()["meta"]
    assert meta["status"] == "list_only"
    assert meta["summary"] is None
    assert "admin" in meta["summary_error"]

    assert _put(admin_client, "SUMMARY_ENABLED", True).status_code == 200
    assert client.get("/api/v1/journals", params={"filter[q]": "x"}).json()["meta"]["status"] == "full"


def test_rate_limit_edit_applies_live(admin_client):
    from service import main as app

    app._request_limiter.reset()
    assert _put(admin_client, "RATE_LIMIT_PER_MINUTE", 1).status_code == 200
    client = make_client([0.1])
    assert client.get("/api/v1/journals", params={"filter[q]": "x"}).status_code == 200
    assert client.get("/api/v1/journals", params={"filter[q]": "x"}).status_code == 429
    app._request_limiter.reset()


@pytest.mark.parametrize(
    "key,value,requires",
    [
        ("EMBED_DEVICE", "cpu", "restart"),
        ("EMBEDDING_MODEL", "model/lain", "rebuild_index"),
        ("GEMINI_API_KEY", "rahasia", "restart"),
    ],
)
def test_non_live_risks_are_saved_with_apply_guidance(admin_client, key, value, requires):
    r = _put(admin_client, key, value)
    assert r.status_code == 200
    body = r.json()
    assert body["applied"] is False
    assert body["requires"] == requires
    assert body["guidance"]
    assert overrides.load()[key] == value


def test_invalid_values_do_not_persist(admin_client):
    for key, value in [
        ("THRESHOLD_DEFAULT", "tinggi"),
        ("SUMMARY_ENABLED", "mungkin"),
        ("THRESHOLD_DEFAULT", 0.95),
        ("SUMMARY_TOP_K", 200),
    ]:
        r = _put(admin_client, key, value)
        assert r.status_code == 422, (key, value, r.text)
    assert overrides.load() == {}


def test_invalid_numbers_are_not_silently_truncated(admin_client):
    for key, value in [
        ("SEARCH_N_RESULTS", 10.5),
        ("LLM_TIMEOUT_SECONDS", "nan"),
        ("LLM_TIMEOUT_SECONDS", "inf"),
    ]:
        r = _put(admin_client, key, value)
        assert r.status_code == 422, (key, value, r.text)
    assert overrides.load() == {}


def test_override_file_is_owner_only_on_posix(admin_client):
    import os

    assert _put(admin_client, "THRESHOLD_DEFAULT", 0.45).status_code == 200
    path = overrides.overrides_path()
    if hasattr(os, "getuid"):
        assert os.stat(path).st_mode & 0o077 == 0


def test_unknown_key_and_auth_required(admin_client):
    assert _put(admin_client, "TIDAK_ADA", 1).status_code == 404
    admin_client.post("/api/v1/admin/logout")
    assert _put(admin_client, "THRESHOLD_DEFAULT", 0.5).status_code == 401
    assert admin_client.get("/api/v1/admin/catalog").status_code == 401
    assert admin_client.get("/api/v1/admin/settings").status_code == 401


def test_override_clearing_returns_to_environment(admin_client, monkeypatch):
    monkeypatch.setenv("THRESHOLD_DEFAULT", "0.55")
    assert _put(admin_client, "THRESHOLD_DEFAULT", 0.40).status_code == 200
    assert runtime.runtime_settings().threshold_default == 0.40
    r = admin_client.put(
        "/api/v1/admin/settings", json={"key": "THRESHOLD_DEFAULT", "reset": True}
    )
    assert r.status_code == 200
    assert runtime.runtime_settings().threshold_default == 0.55
    assert "THRESHOLD_DEFAULT" not in overrides.load()

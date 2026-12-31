"""Tests for restart/rebuild apply modes, pending status, and env bootstrap."""

import dataclasses
import json

import pytest
from fastapi.testclient import TestClient

from common import config
from service.admin import auth, bootstrap, overrides, runtime
from service.admin.auth import hash_password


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


class _Collection:
    def __init__(self, metadata):
        self.metadata = metadata


def test_status_reports_pending_restart_and_rebuild(admin_client):
    from service import main as app

    app.app.state.collection = _Collection({
        "embedding_model": "model/lama",
        "embed_dtype": "float32",
        "embed_max_seq_length": 256,
        "build_device": "cpu",
    })
    assert admin_client.put(
        "/api/v1/admin/settings", json={"key": "EMBED_DEVICE", "value": "cpu"}
    ).status_code == 200
    assert admin_client.put(
        "/api/v1/admin/settings", json={"key": "GEMINI_MODEL", "value": "gemini-2.5-flash"}
    ).status_code == 200
    assert admin_client.put(
        "/api/v1/admin/settings", json={"key": "EMBEDDING_MODEL", "value": "model/baru"}
    ).status_code == 200

    status = admin_client.get("/api/v1/admin/status").json()
    assert status["pending_restart"] == ["EMBED_DEVICE", "GEMINI_MODEL"]
    assert status["pending_rebuild"] == ["EMBEDDING_MODEL"]
    assert status["requires_restart"] is True
    assert status["requires_rebuild"] is True
    assert status["index_mismatch"]["EMBEDDING_MODEL"] == {
        "index": "model/lama", "configured": "model/baru"
    }
    assert status["active_job"] is None


def test_status_reports_index_mismatch_without_overrides(admin_client):
    from service import main as app

    app.app.state.collection = _Collection({
        "embedding_model": config.SETTINGS.model_name,
        "embed_dtype": "float16",
        "embed_max_seq_length": 0,
        "build_device": "cpu",
    })
    status = admin_client.get("/api/v1/admin/status").json()
    assert status["pending_restart"] == []
    assert status["pending_rebuild"] == []
    assert status["requires_rebuild"] is True
    assert "EMBED_DTYPE" in status["index_mismatch"]


def test_status_clean_collection_has_no_mismatch(admin_client):
    from service import main as app

    app.app.state.collection = _Collection({
        "embedding_model": config.SETTINGS.model_name,
        "embed_dtype": "float32",
        "embed_max_seq_length": 0,
        "build_device": "cpu",
    })
    status = admin_client.get("/api/v1/admin/status").json()
    assert status["index_mismatch"] is None
    assert status["requires_restart"] is False
    assert status["requires_rebuild"] is False


def test_restart_preflight_rejects_settings_that_would_break_startup(admin_client):
    # TZ has no catalog choices, but Settings.from_env validates IANA zones.
    r = admin_client.put(
        "/api/v1/admin/settings", json={"key": "TZ", "value": "Bukan/Zona"}
    )
    assert r.status_code == 422
    assert r.json()["errors"][0]["code"] == "restart_preflight_failed"
    assert "restart" in r.json()["errors"][0]["detail"].lower()
    assert "TZ" not in overrides.load()

    assert admin_client.put(
        "/api/v1/admin/settings", json={"key": "TZ", "value": "Asia/Jakarta"}
    ).status_code == 200
    assert overrides.load()["TZ"] == "Asia/Jakarta"


def test_status_survives_missing_or_broken_collection(admin_client):
    assert admin_client.get("/api/v1/admin/status").json()["index_mismatch"] is None

    class _Broken:
        @property
        def metadata(self):
            raise RuntimeError("collection not open")

    r = admin_client.get("/api/v1/admin/status")
    assert r.status_code == 200
    assert r.json()["index_mismatch"] is None


def test_bootstrap_applies_overrides_to_environ(monkeypatch, tmp_path):
    temp = tmp_path / "temp"
    admin_dir = temp.parent / "admin"
    admin_dir.mkdir(parents=True)
    (admin_dir / "overrides.json").write_text(
        json.dumps({"EMBED_DEVICE": "cpu", "CORS_ALLOW_ORIGINS": "http://localhost:5173"}),
        encoding="utf-8",
    )
    monkeypatch.setenv("TEMP_DIR", str(temp))
    monkeypatch.delenv("EMBED_DEVICE", raising=False)
    monkeypatch.delenv("CORS_ALLOW_ORIGINS", raising=False)
    applied = bootstrap.apply_overrides_to_env()
    assert applied["EMBED_DEVICE"] == "cpu"
    assert config.Settings.from_env().embed_device == "cpu"


def test_secret_edit_is_never_returned_or_logged(admin_client, caplog):
    secret = "super-rahasia-jangan-tampil"
    r = admin_client.put(
        "/api/v1/admin/settings",
        json={"key": "GEMINI_API_KEY", "value": secret},
    )
    assert r.status_code == 200
    assert secret not in r.text
    assert r.json()["configured"] is True
    assert "value" not in r.json()
    assert not any(
        secret in record.getMessage() or secret in str(record.__dict__)
        for record in caplog.records
    )
    get = admin_client.get("/api/v1/admin/settings").json()["settings"]["GEMINI_API_KEY"]
    assert get == {"configured": True, "source": "override", "apply_mode": "restart_required"}

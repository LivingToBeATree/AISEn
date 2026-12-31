"""Tests for the admin job queue, confirmation, single-writer guard, and worker."""

import dataclasses
from contextlib import nullcontext
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from common import config
from service.admin import auth, jobs, runtime, worker
from service.admin.auth import hash_password


@pytest.fixture
def admin_client(monkeypatch, tmp_path):
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password("rahasia-kuat"))
    monkeypatch.setattr(
        config, "SETTINGS", dataclasses.replace(config.SETTINGS, temp_dir=str(temp))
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


def _post_job(client, action="run_ingest", token="JALANKAN INGEST"):
    return client.post("/api/v1/admin/jobs", json={"action": action, "confirm_token": token})


def test_confirmation_and_unknown_action(admin_client):
    r = _post_job(admin_client, token="salah")
    assert r.status_code == 422
    assert r.json()["errors"][0]["code"] == "confirmation_required"
    assert "JALANKAN INGEST" in r.json()["errors"][0]["detail"]
    assert _post_job(admin_client, action="tidak_ada").status_code == 404
    assert jobs.list_jobs() == []


def test_enqueue_status_and_get_job(admin_client):
    r = _post_job(admin_client)
    assert r.status_code == 202
    record = r.json()["job"]
    assert record["status"] == "queued"
    assert record["action"] == "run_ingest"
    assert record["requested_by"] == "admin"
    assert record["created_at"]

    assert admin_client.get("/api/v1/admin/jobs").json()["jobs"][0]["id"] == record["id"]
    assert admin_client.get(f"/api/v1/admin/jobs/{record['id']}").json()["status"] == "queued"
    assert admin_client.get("/api/v1/admin/status").json()["active_job"]["id"] == record["id"]
    assert admin_client.get("/api/v1/admin/jobs/tidak-ada").status_code == 404


def test_single_job_at_a_time_reports_lock_holder(admin_client):
    temp = Path(config.SETTINGS.temp_dir)
    (temp / ".ingest.lock").write_text("pid 4242 started 2026-12-31T00:00:00+00:00", encoding="utf-8")
    assert _post_job(admin_client).status_code == 202

    r = _post_job(admin_client)
    assert r.status_code == 409
    error = r.json()["errors"][0]
    assert error["code"] == "job_in_progress"
    assert "pid 4242" in error["detail"]
    assert len(jobs.list_jobs()) == 1


def test_worker_runs_cli_action_and_marks_succeeded(admin_client, monkeypatch):
    from ingestion.cli import main as cli_main

    calls = []

    def fake_main(argv=None):
        calls.append(list(argv))
        return 0

    monkeypatch.setattr(cli_main, "main", fake_main)
    assert _post_job(admin_client).status_code == 202
    record = worker.run_once()
    assert record["status"] == "succeeded"
    assert record["finished_at"]
    assert calls == [["--all"]]
    assert jobs.active_job() is None
    assert admin_client.put(
        "/api/v1/admin/jobs",
        json={"action": "run_ingest", "confirm_token": "JALANKAN INGEST"},
    ).status_code == 405


def test_worker_marks_failure(admin_client, monkeypatch):
    from ingestion.cli import main as cli_main

    def broken_main(argv=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(cli_main, "main", broken_main)
    _post_job(admin_client)
    record = worker.run_once()
    assert record["status"] == "failed"
    assert "boom" in record["error"]
    assert record["finished_at"]


def test_delete_data_only_touches_sandboxed_paths(admin_client, monkeypatch, tmp_path):
    data = tmp_path / "data"
    db = data / "vector_db"
    temp = data / "temp"
    db.mkdir(parents=True)
    temp.mkdir(parents=True)
    (db / "chroma.sqlite3").write_text("db", encoding="utf-8")
    (temp / "harvested.jsonl").write_text("data", encoding="utf-8")
    (temp / ".ingest.lock").write_text("pid 1", encoding="utf-8")
    monkeypatch.setenv("CHROMA_DB_PATH", str(db))
    monkeypatch.setenv("TEMP_DIR", str(temp))
    monkeypatch.setattr(worker.Path, "cwd", classmethod(lambda cls: data.parent))
    from ingestion.support import locking

    monkeypatch.setattr(locking, "ingest_lock", lambda: nullcontext())
    _post_job(admin_client, "delete_data", "HAPUS DATA")
    record = worker.run_once()
    assert record["status"] == "succeeded"
    assert not db.exists()
    assert not (temp / "harvested.jsonl").exists()
    assert (temp / ".ingest.lock").exists()


def test_jobs_require_admin_session(admin_client):
    admin_client.post("/api/v1/admin/logout")
    assert admin_client.get("/api/v1/admin/jobs").status_code == 401
    assert _post_job(admin_client).status_code == 401

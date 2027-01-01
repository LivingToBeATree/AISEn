"""Tests for the append-only, redacted admin audit log."""

import dataclasses
import json

import pytest
from fastapi.testclient import TestClient

from common import config
from service.admin import audit, auth, runtime
from service.admin.auth import hash_password


@pytest.fixture
def admin_client(monkeypatch, tmp_path):
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password("rahasia-kuat"))
    monkeypatch.setenv("GEMINI_API_KEY", "rahasia-gemini-xyz")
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


def _raw_lines():
    return audit.audit_path().read_text(encoding="utf-8").splitlines()


def test_login_and_logout_are_recorded(admin_client):
    events = admin_client.get("/api/v1/admin/audit").json()["events"]
    assert [e["action"] for e in events] == ["login"]
    assert events[0]["actor"] == "admin"
    assert events[0]["outcome"] == "success"
    assert events[0]["request_id"]
    assert events[0]["timestamp"]

    assert admin_client.post("/api/v1/admin/logout").status_code == 200
    failed = admin_client.post(
        "/api/v1/admin/login",
        json={"username": "admin", "password": "salah"},
    )
    assert failed.status_code == 401
    assert admin_client.post(
        "/api/v1/admin/login",
        json={"username": "admin", "password": "rahasia-kuat"},
    ).status_code == 200
    events = admin_client.get("/api/v1/admin/audit").json()["events"]
    assert [e["action"] for e in events] == ["login", "login", "logout", "login"]
    assert [e["outcome"] for e in events] == [
        "success", "failed", "success", "success",
    ]
    assert events[1]["detail"] == "invalid_credentials"


def test_secret_values_and_fields_never_reach_audit(admin_client):
    r = admin_client.put(
        "/api/v1/admin/settings",
        json={"key": "GEMINI_API_KEY", "value": "kunci-baru-rahasia"},
    )
    assert r.status_code == 200
    assert r.json()["configured"] is True

    # A secret typed into the username field is also scrubbed from the actor.
    admin_client.post(
        "/api/v1/admin/login",
        json={"username": "kunci-baru-rahasia", "password": "salah"},
    )
    raw = "\n".join(_raw_lines())
    assert "kunci-baru-rahasia" not in raw
    assert "rahasia-gemini-xyz" not in raw
    assert "rahasia-kuat" not in raw
    assert "<redacted>" in raw

    events = admin_client.get("/api/v1/admin/audit").json()["events"]
    changed = next(e for e in events if e["action"] == "setting_changed")
    assert changed["key"] == "GEMINI_API_KEY"
    assert changed["actor"] == "admin"
    assert changed["before"] == "<redacted>"
    assert changed["after"] == "<redacted>"
    assert changed["outcome"] == "success"
    failed = next(e for e in events if e["outcome"] == "failed")
    assert failed["actor"] == "<redacted>"


def test_setting_change_records_before_and_after(admin_client):
    r = admin_client.put(
        "/api/v1/admin/settings",
        json={"key": "SEARCH_N_RESULTS", "value": 42},
    )
    assert r.status_code == 200
    events = admin_client.get(
        "/api/v1/admin/audit", params={"action": "setting_changed"}
    ).json()["events"]
    assert len(events) == 1
    assert events[0]["key"] == "SEARCH_N_RESULTS"
    assert events[0]["after"] == 42
    assert events[0]["actor"] == "admin"

    invalid = admin_client.put(
        "/api/v1/admin/settings",
        json={"key": "SEARCH_N_RESULTS", "value": 999},
    )
    assert invalid.status_code == 422
    events = admin_client.get(
        "/api/v1/admin/audit", params={"action": "setting_changed"}
    ).json()["events"]
    assert events[0]["outcome"] == "failed"
    assert events[0]["key"] == "SEARCH_N_RESULTS"


def test_job_events_and_filters(admin_client, monkeypatch):
    from ingestion.cli import main as cli_main

    monkeypatch.setattr(cli_main, "main", lambda argv=None: 0)
    bad = admin_client.post(
        "/api/v1/admin/jobs",
        json={"action": "run_ingest", "confirm_token": "JALANKAN INGEST-DULU"},
    )
    assert bad.status_code == 422
    assert "JALANKAN INGEST-DULU" not in "\n".join(_raw_lines())

    created = admin_client.post(
        "/api/v1/admin/jobs",
        json={"action": "run_ingest", "confirm_token": "JALANKAN INGEST"},
    )
    assert created.status_code == 202
    job_id = created.json()["job"]["id"]

    from service.admin import worker

    assert worker.run_once()["status"] == "succeeded"
    events = admin_client.get(
        "/api/v1/admin/audit", params={"action": "job_enqueued"}
    ).json()["events"]
    assert [e["outcome"] for e in events] == ["success", "failed"]
    assert events[0]["job_id"] == job_id
    assert events[0]["actor"] == "admin"
    assert events[0]["key"] == "run_ingest"

    finished = admin_client.get(
        "/api/v1/admin/audit", params={"actor": "worker"}
    ).json()["events"]
    assert [e["action"] for e in finished] == ["job_finished", "job_started"]
    assert all(e["job_id"] == job_id for e in finished)
    assert finished[0]["outcome"] == "success"


def test_audit_is_append_only_and_skips_malformed_lines(admin_client):
    audit.record("custom", actor="ops", detail="before")
    with audit.audit_path().open("a", encoding="utf-8") as handle:
        handle.write("{not json\n")
    audit.record("custom", actor="ops", detail="after")
    events = admin_client.get("/api/v1/admin/audit", params={"action": "custom"}).json()["events"]
    assert [e["detail"] for e in events] == ["after", "before"]
    assert len(_raw_lines()) == len(
        admin_client.get("/api/v1/admin/audit", params={"limit": 500}).json()["events"]
    ) + 1  # the malformed line stays on disk, never rewritten


def test_password_hash_is_scrubbed_from_detail(admin_client):
    import os

    stored_hash = os.environ["ADMIN_PASSWORD_HASH"]
    audit.record("custom", actor="ops", detail=f"error: {stored_hash} bocor")
    raw = audit.audit_path().read_text(encoding="utf-8")
    assert stored_hash not in raw
    assert "<redacted>" in raw
    assert stored_hash not in json.dumps(
        admin_client.get("/api/v1/admin/audit", params={"action": "custom"}).json()
    )


def test_concurrent_appends_keep_lines_intact(admin_client):
    from concurrent.futures import ThreadPoolExecutor

    def write(i):
        audit.record("custom", actor="ops", detail=f"entry-{i}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(40)))
    events = admin_client.get(
        "/api/v1/admin/audit", params={"action": "custom", "limit": 500}
    ).json()["events"]
    assert len(events) == 40
    assert {event["detail"] for event in events} == {f"entry-{i}" for i in range(40)}
    assert len(_raw_lines()) == 41  # 40 custom entries + the fixture's login


def test_detail_is_capped_and_patterns_redacted(admin_client, monkeypatch):
    secret = "super-secret-token"
    monkeypatch.setenv("GEMINI_API_KEY", secret)
    audit.record(
        "custom",
        actor="ops",
        detail=(
            f"Bearer {secret} api_key={secret} "
            f"url=https://user:{secret}@example.com/x " + ("x" * 5000)
        ),
    )
    raw = audit.audit_path().read_text(encoding="utf-8")
    assert secret not in raw
    assert "Bearer <redacted>" in raw
    assert "api_key=<redacted>" in raw
    assert "https://user:<redacted>@example.com/x" in raw
    events = admin_client.get("/api/v1/admin/audit", params={"action": "custom"}).json()["events"]
    detail = events[0]["detail"]
    assert secret not in detail
    assert detail.endswith("...")
    assert len(detail) <= 4000


def test_audit_rotates_by_size(admin_client, monkeypatch):
    monkeypatch.setenv("ADMIN_AUDIT_MAX_BYTES", "700")
    monkeypatch.setenv("ADMIN_AUDIT_MAX_FILES", "3")
    for i in range(12):
        audit.record("custom", actor="ops", detail=f"entry-{i}-" + ("y" * 60))
    path = audit.audit_path()
    assert path.exists()
    assert path.with_name("audit.jsonl.1").exists()
    assert not path.with_name("audit.jsonl.4").exists()
    events = admin_client.get(
        "/api/v1/admin/audit", params={"action": "custom", "limit": 500}
    ).json()["events"]
    assert events  # newest entries remain readable
    # all stored lines are valid json
    for p in [path, path.with_name("audit.jsonl.1"), path.with_name("audit.jsonl.2"), path.with_name("audit.jsonl.3")]:
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                json.loads(line)


def test_audit_requires_admin_and_bounds_limit(admin_client):
    assert admin_client.get("/api/v1/admin/audit").status_code == 200
    assert admin_client.get("/api/v1/admin/audit?limit=0").status_code == 422
    assert admin_client.get("/api/v1/admin/audit?limit=501").status_code == 422
    admin_client.post("/api/v1/admin/logout")
    assert admin_client.get("/api/v1/admin/audit").status_code == 401

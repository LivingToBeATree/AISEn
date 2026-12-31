"""File-backed job queue shared by the admin API and the admin worker.

The API only enqueues and reads job records; the worker (built with `INGEST=1`)
executes them and reuses `ingestion.support.locking.ingest_lock` as the
single-writer guard. All state lives in git-ignored `data/admin/jobs/`, inside
the same bind-mounted `../data` as the Chroma DB and the lock file, so both
processes see the same queue.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from service.admin.catalog import ACTION_BY_KEY
from service.admin.overrides import admin_dir

ACTIVE_STATUSES = frozenset({"queued", "running"})
_lock = threading.Lock()


def jobs_dir() -> Path:
    return admin_dir() / "jobs"


def lock_holder() -> str | None:
    """Read the `.ingest.lock` holder written by `ingest_lock()`, if any."""
    from common import config

    path = Path(config.SETTINGS.temp_dir).resolve() / ".ingest.lock"
    try:
        return path.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _new_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{secrets.token_hex(3)}"


def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    return data if isinstance(data, dict) else None


def _write(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def get_job(job_id: str) -> dict | None:
    """Return one job record by id, or None."""
    if not job_id or "/" in job_id or "\\" in job_id or ".." in job_id:
        return None
    return _read(jobs_dir() / f"{job_id}.json")


def list_jobs(limit: int = 50) -> list[dict]:
    """Most recent jobs first."""
    directory = jobs_dir()
    if not directory.exists():
        return []
    records = []
    for path in directory.glob("*.json"):
        record = _read(path)
        if record is not None:
            records.append(record)
    records.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)
    return records[:limit]


def active_job() -> dict | None:
    """Return the queued/running job, if one exists (single writer at a time)."""
    for record in reversed(list_jobs(limit=200)):
        if record.get("status") in ACTIVE_STATUSES:
            return record
    return None


def enqueue(action: str, requested_by: str, confirm_token: str) -> dict:
    """Validate destructive-action confirmation and write a `queued` job atomically."""
    spec = ACTION_BY_KEY.get(action)
    if spec is None:
        raise KeyError(action)
    if confirm_token != spec.confirm_phrase:
        raise ValueError("confirmation_required")
    with _lock:
        if active_job() is not None:
            raise RuntimeError("job_in_progress")
        record = {
            "id": _new_id(),
            "action": action,
            "label": spec.label,
            "requested_by": requested_by,
            "created_at": _utc_now(),
            "started_at": None,
            "finished_at": None,
            "status": "queued",
            "progress": "Menunggu worker...",
            "error": None,
            "command": spec.command,
        }
        _write(jobs_dir() / f"{record['id']}.json", record)
        return record


def claim_next() -> dict | None:
    """Atomically move the oldest `queued` job to `running`."""
    with _lock:
        records = list_jobs(limit=200)
        queued = [r for r in reversed(records) if r.get("status") == "queued"]
        if not queued:
            return None
        record = queued[0]
        record["status"] = "running"
        record["started_at"] = _utc_now()
        record["progress"] = f"Menjalankan {record['label']}..."
        _write(jobs_dir() / f"{record['id']}.json", record)
        return record


def update_job(job_id: str, **changes: Any) -> dict | None:
    with _lock:
        record = get_job(job_id)
        if record is None:
            return None
        record.update(changes)
        _write(jobs_dir() / f"{job_id}.json", record)
        return record

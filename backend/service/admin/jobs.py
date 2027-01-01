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
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from service.admin.catalog import ACTION_BY_KEY
from service.admin.overrides import admin_dir

ACTIVE_STATUSES = frozenset({"queued", "running"})
_lock = threading.Lock()


def jobs_dir() -> Path:
    return admin_dir() / "jobs"


@contextmanager
def _queue_file_lock() -> Iterator[None]:
    """Cross-process guard for queue mutations (POSIX flock, same as audit/ingest_lock).

    The in-process `threading.Lock` prevents races inside one process; this
    lock prevents two API/worker processes sharing `../data` from claiming or
    enqueuing the same job at once. On non-POSIX platforms the flock is skipped
    (single-host dev); Docker/Linux deployments are the enforced target.
    """
    path = jobs_dir() / ".queue.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        handle = path.open("a+", encoding="utf-8")
        try:
            if os.name != "nt":
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            yield
        finally:
            if os.name != "nt":
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            handle.close()


def _pid_alive(pid: int) -> bool:
    """True only when a PID is confirmed alive or inaccessible (owned by another user)."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFO
        if handle:
            kernel32.CloseHandle(handle)
            return True
        return kernel32.GetLastError() == 5  # ERROR_ACCESS_DENIED => still exists
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists, owned by another user
    except OSError:
        return True
    return True


def lock_holder() -> str | None:
    """Read `.ingest.lock` holder, ignoring a leftover from a dead PID.

    `ingest_lock()` writes `pid <N> started ...`. A crashed worker leaves that
    text behind even though POSIX `flock` was already released; reporting that
    dead PID in a 409 would send the admin chasing a ghost. The lock file is
    never deleted or bypassed.
    """
    from common import config

    path = Path(config.SETTINGS.temp_dir).resolve() / ".ingest.lock"
    try:
        holder = path.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None
    if holder:
        parts = holder.split()
        if len(parts) >= 2 and parts[0] == "pid":
            try:
                if not _pid_alive(int(parts[1])):
                    return None
            except ValueError:
                pass
    return holder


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


def _all_records() -> list[dict]:
    """All job records, most recent first (no arbitrary cap for queue checks)."""
    directory = jobs_dir()
    if not directory.exists():
        return []
    records = []
    for path in directory.glob("*.json"):
        record = _read(path)
        if record is not None:
            records.append(record)
    records.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)
    return records


def list_jobs(limit: int = 50) -> list[dict]:
    """Most recent jobs first."""
    return _all_records()[:limit]


def active_job() -> dict | None:
    """Return the queued/running job, if one exists (single writer at a time)."""
    for record in reversed(_all_records()):
        if record.get("status") in ACTIVE_STATUSES:
            return record
    return None


def recover_stale_jobs() -> list[dict]:
    """Fail `running` jobs whose worker process is gone (call on worker startup).

    A killed worker leaves `status="running"` forever, which would block every
    later enqueue. `claim_next()` stamps `worker_pid`; if that PID is dead (or
    absent from a pre-hardening record), the job is marked `failed` so an admin
    can re-enqueue it explicitly. Live workers' jobs are untouched.
    """
    recovered = []
    with _queue_file_lock():
        for record in _all_records():
            if record.get("status") != "running":
                continue
            pid = record.get("worker_pid")
            if pid is not None and _pid_alive(int(pid)):
                continue
            record.update(
                status="failed",
                error="Worker berhenti sebelum job selesai; jalankan ulang dengan konfirmasi.",
                progress="Gagal (worker terhenti).",
                finished_at=_utc_now(),
            )
            _write(jobs_dir() / f"{record['id']}.json", record)
            recovered.append(record)
    return [item for item in recovered if item is not None]


def enqueue(action: str, requested_by: str, confirm_token: str) -> dict:
    """Validate destructive-action confirmation and write a `queued` job atomically."""
    spec = ACTION_BY_KEY.get(action)
    if spec is None:
        raise KeyError(action)
    if confirm_token != spec.confirm_phrase:
        raise ValueError("confirmation_required")
    with _queue_file_lock():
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
    with _queue_file_lock():
        queued = [r for r in reversed(_all_records()) if r.get("status") == "queued"]
        if not queued:
            return None
        record = queued[0]
        record["status"] = "running"
        record["started_at"] = _utc_now()
        record["worker_pid"] = os.getpid()
        record["progress"] = f"Menjalankan {record['label']}..."
        _write(jobs_dir() / f"{record['id']}.json", record)
        return record


def update_job(job_id: str, **changes: Any) -> dict | None:
    with _queue_file_lock():
        record = get_job(job_id)
        if record is None:
            return None
        record.update(changes)
        _write(jobs_dir() / f"{job_id}.json", record)
        return record

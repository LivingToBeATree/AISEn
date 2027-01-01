"""Admin job worker: runs heavy ingest/rebuild/delete jobs one at a time.

Run from `backend/` with `python -m service.admin.worker` (local dev) or as the
`admin-worker` Compose service, which uses the `INGEST=1` image so the
`ingestion/` package is available. The serving image deliberately omits
`ingestion/`, so the API only enqueues and reads job records.

Single-writer guarantee: CLI actions acquire `ingestion.support.locking.ingest_lock`
inside `ingestion.cli.main`; `delete_data` acquires the same lock directly.
Both write `pid ... started ...` into `TEMP_DIR/.ingest.lock`, which the API
reads to explain 409 `job_in_progress`.
"""

from __future__ import annotations

import argparse
import os
import shutil
import time
from pathlib import Path

from service.admin import bootstrap  # noqa: E402 - must precede common.config import

bootstrap.apply_overrides_to_env()

from common import config
from common.log import configure_logging
from service.admin import audit, jobs

log = configure_logging("aisen.admin")

_CLI_ARGS = {
    "run_ingest": ["--all"],
    "rebuild_index": ["--index", "--fresh"],
}


def _delete_data() -> None:
    """Remove Chroma DB and resumable TEMP_DIR contents, keeping the lock file."""
    s = config.Settings.from_env()
    root = (Path.cwd() / "data").resolve()
    db = Path(s.db_path).resolve()
    temp = Path(s.temp_dir).resolve()
    for target in (db, temp):
        if target != root and root not in target.parents:
            raise RuntimeError(
                f"Refusing to delete {target}: outside {root}."
            )
    if db.exists():
        if db.is_dir():
            shutil.rmtree(db)
        else:
            db.unlink()
    if temp.exists() and temp.is_dir():
        for child in temp.iterdir():
            if child.name == ".ingest.lock":
                continue  # held by ingest_lock() for the duration of this job
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    log.info(
        "admin data deleted",
        extra={"event": "admin_job_data_deleted", "extra_data": {
            "db": str(db), "temp": str(temp),
        }},
    )


def execute_job(record: dict) -> None:
    """Run one claimed job; raises on failure so the caller marks it `failed`."""
    action = record["action"]
    audit.record(
        "job_started", actor="worker", key=action, job_id=record["id"],
    )
    log.info(
        "admin job started",
        extra={"event": "admin_job_started", "extra_data": {
            "job_id": record["id"], "action": action,
            "requested_by": record.get("requested_by"),
        }},
    )
    if action == "delete_data":
        from ingestion.support.locking import ingest_lock

        with ingest_lock():
            _delete_data()
    elif action in _CLI_ARGS:
        from ingestion.cli import main as cli_main

        code = cli_main.main(list(_CLI_ARGS[action]))
        if code != 0:
            raise RuntimeError(f"ingest exited with code {code}")
    else:
        raise RuntimeError(f"unknown action: {action}")


def run_once() -> dict | None:
    """Claim and execute at most one job; return the finished record or None."""
    bootstrap.apply_overrides_to_env()
    record = jobs.claim_next()
    if record is None:
        return None
    try:
        execute_job(record)
    except Exception as exc:  # noqa: BLE001 - job status must always be recorded
        log.exception(
            "admin job failed",
            extra={"event": "admin_job_failed", "extra_data": {
                "job_id": record["id"], "action": record["action"],
                "error_type": type(exc).__name__,
            }},
        )
        detail = audit.scrub_text(f"{type(exc).__name__}: {exc}")
        finished = jobs.update_job(
            record["id"], status="failed", error=detail,
            progress="Gagal.", finished_at=jobs._utc_now(),
        )
        audit.record(
            "job_finished", actor="worker", key=record["action"],
            job_id=record["id"], outcome="failed", after="failed",
            detail=detail,
        )
        return finished
    log.info(
        "admin job completed",
        extra={"event": "admin_job_completed", "extra_data": {
            "job_id": record["id"], "action": record["action"],
        }},
    )
    finished = jobs.update_job(
        record["id"], status="succeeded", progress="Selesai.",
        finished_at=jobs._utc_now(),
    )
    audit.record(
        "job_finished", actor="worker", key=record["action"],
        job_id=record["id"], outcome="success", after="succeeded",
    )
    return finished


def _default_poll_seconds() -> float:
    """Never let a bad `ADMIN_WORKER_POLL_SECONDS` put the worker in a crash loop."""
    try:
        value = float(os.getenv("ADMIN_WORKER_POLL_SECONDS", "2"))
        if 0.2 <= value <= 3600 and value == value:  # finite, sane range
            return value
    except ValueError:
        pass
    return 2.0


def main() -> None:
    parser = argparse.ArgumentParser(description="AISEn admin job worker")
    parser.add_argument(
        "--once", action="store_true",
        help="process at most one queued job and exit",
    )
    parser.add_argument(
        "--poll-seconds", type=float,
        default=_default_poll_seconds(),
        help="seconds between queue polls",
    )
    args = parser.parse_args()
    bootstrap.apply_overrides_to_env()
    recovered = jobs.recover_stale_jobs()
    if recovered:
        log.warning(
            "admin stale jobs recovered",
            extra={"event": "admin_stale_jobs_recovered", "extra_data": {
                "job_ids": [item["id"] for item in recovered],
            }},
        )
    log.info(
        "admin worker ready",
        extra={"event": "admin_worker_ready", "extra_data": {"once": args.once}},
    )
    while True:
        if run_once() is None:
            if args.once:
                return
            time.sleep(max(0.2, args.poll_seconds))


if __name__ == "__main__":
    main()

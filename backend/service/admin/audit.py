"""Append-only audit history for admin actions.

Every login, logout, setting change, and job request is written as one JSON line
in git-ignored `data/admin/audit.jsonl`, inside the shared `../data` mount so
the API and `admin-worker` append to the same file. Entries are redacted before
writing: secret values and secret-shaped field names never reach disk or
`GET /api/v1/admin/audit`.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from service.admin.overrides import admin_dir

REDACTED = "<redacted>"
_SENSITIVE_FIELDS = frozenset({
    "password",
    "password_hash",
    "admin_password_hash",
    "confirm_token",
    "token",
    "secret",
    "secret_key",
    "private_key",
    "credential",
    "authorization",
    "cookie",
    "set_cookie",
    "api_key",
    "apikey",
    "x-api-key",
    "gemini_api_key",
    "alert_webhook_url",
})
_lock = threading.Lock()


def audit_path() -> Path:
    return admin_dir() / "audit.jsonl"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _secret_values() -> tuple[str, ...]:
    """Current secret values from overrides/env, for scrubbing free-text fields."""
    from service.admin.runtime import runtime_env

    return tuple(
        value
        for value in (
            runtime_env("GEMINI_API_KEY"),
            runtime_env("ALERT_WEBHOOK_URL"),
            os.getenv("ADMIN_PASSWORD_HASH", ""),
        )
        if value
    )


def _scrub_text(value: str, secrets: tuple[str, ...]) -> str:
    for secret in secrets:
        if secret and secret in value:
            value = value.replace(secret, REDACTED)
    return value


def _redact(value: Any, secrets: tuple[str, ...]) -> Any:
    if isinstance(value, dict):
        return {
            key: (
                REDACTED
                if str(key).lower() in _SENSITIVE_FIELDS or key in _SENSITIVE_FIELDS
                else _redact(item, secrets)
            )
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact(item, secrets) for item in value]
    if isinstance(value, str):
        return _scrub_text(value, secrets)
    return value


def record(
    action: str,
    *,
    actor: str,
    outcome: str = "success",
    key: str | None = None,
    before: Any = None,
    after: Any = None,
    request_id: str | None = None,
    job_id: str | None = None,
    detail: str | None = None,
) -> dict:
    """Append one redacted audit entry; returns the entry written."""
    secrets = _secret_values()
    entry = _redact(
        {
            "timestamp": _utc_now(),
            "actor": actor,
            "action": action,
            "key": key,
            "before": before,
            "after": after,
            "outcome": outcome,
            "request_id": request_id,
            "job_id": job_id,
            "detail": detail,
        },
        secrets,
    )
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    path = audit_path()
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            # API and admin-worker are separate processes sharing ../data;
            # flock keeps each JSON line intact on POSIX (Windows append mode
            # serialises small writes via the CRT).
            if os.name != "nt":
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                handle.write(line)
                handle.flush()
            finally:
                if os.name != "nt":
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return entry


def list_events(
    limit: int = 100,
    *,
    action: str | None = None,
    actor: str | None = None,
) -> list[dict]:
    """Newest-first audit entries, optionally filtered by action or actor."""
    path = audit_path()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (FileNotFoundError, OSError):
        return []
    events = []
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict):
            continue
        if action and entry.get("action") != action:
            continue
        if actor and entry.get("actor") != actor:
            continue
        events.append(entry)
        if len(events) >= limit:
            break
    return events

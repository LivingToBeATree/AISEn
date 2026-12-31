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
    "confirm_token",
    "token",
    "secret",
    "authorization",
    "cookie",
    "set_cookie",
    "api_key",
    "GEMINI_API_KEY",
    "ALERT_WEBHOOK_URL",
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
        for key in ("GEMINI_API_KEY", "ALERT_WEBHOOK_URL")
        if (value := runtime_env(key))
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
            handle.write(line)
            handle.flush()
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

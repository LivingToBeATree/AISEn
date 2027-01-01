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
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from service.admin.overrides import admin_dir

REDACTED = "<redacted>"
_DEFAULT_MAX_BYTES = 10 * 1024 * 1024
_DEFAULT_MAX_FILES = 5
_MAX_DETAIL_CHARS = 4000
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
_BEARER_RE = re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-+/=]+")
_KV_SECRET_RE = re.compile(
    r"(?i)\b(api[_-]?key|token|secret|password|credential)\s*[:=]\s*([^\s,;\"']+)"
)
_URL_USERINFO_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^/\s:@]+:)([^@\s/]+)(@)")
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


def _int_env(name: str, default: int, *, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    if value < minimum or value > maximum:
        return default
    return value


def _max_bytes() -> int:
    return _int_env("ADMIN_AUDIT_MAX_BYTES", _DEFAULT_MAX_BYTES, minimum=256, maximum=500 * 1024 * 1024)


def _max_files() -> int:
    return _int_env("ADMIN_AUDIT_MAX_FILES", _DEFAULT_MAX_FILES, minimum=1, maximum=100)


def _scrub_text(value: str, secrets: tuple[str, ...]) -> str:
    for secret in secrets:
        if secret and secret in value:
            value = value.replace(secret, REDACTED)
    value = _BEARER_RE.sub(rf"\1 {REDACTED}", value)
    value = _KV_SECRET_RE.sub(rf"\1={REDACTED}", value)
    value = _URL_USERINFO_RE.sub(rf"\1{REDACTED}\3", value)
    return value


def scrub_text(value: str) -> str:
    """Redact known secret values and obvious credential patterns from free text."""
    return _scrub_text(value, _secret_values())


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


def _rotate_if_needed(path: Path, *, incoming_bytes: int) -> None:
    max_bytes = _max_bytes()
    max_files = _max_files()
    try:
        size = path.stat().st_size
    except OSError:
        return
    if size + incoming_bytes <= max_bytes:
        return
    for index in range(max_files - 1, 0, -1):
        src = path.with_name(f"{path.name}.{index}")
        dst = path.with_name(f"{path.name}.{index + 1}")
        if src.exists():
            if index + 1 >= max_files:
                src.unlink(missing_ok=True)
            else:
                os.replace(src, dst)
    if path.exists():
        os.replace(path, path.with_name(f"{path.name}.1"))


def _bounded_detail(detail: str | None) -> str | None:
    if detail is None:
        return None
    text = str(detail)
    if len(text) <= _MAX_DETAIL_CHARS:
        return text
    return text[: _MAX_DETAIL_CHARS - 3] + "..."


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
            "detail": _bounded_detail(detail),
        },
        secrets,
    )
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    path = audit_path()
    lock_path = path.with_name(".audit.lock")
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+", encoding="utf-8") as lock_handle:
            # API and admin-worker are separate processes sharing ../data;
            # flock on a dedicated lock file keeps rotation + append atomic on
            # POSIX (Windows append mode serialises small writes via the CRT).
            if os.name != "nt":
                import fcntl

                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
            try:
                _rotate_if_needed(path, incoming_bytes=len(line.encode("utf-8")))
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(line)
                    handle.flush()
            finally:
                if os.name != "nt":
                    fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
        for target in (path, lock_path):
            try:
                os.chmod(target, 0o600)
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

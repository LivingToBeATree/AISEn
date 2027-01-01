"""Persisted admin overrides, stored next to the shared `data/` directory.

`.env` remains the baseline. Admin edits are written to git-ignored
`data/admin/overrides.json`, which lives under the same bind-mounted `../data`
as the Chroma DB and bookkeeping, so the serving API and the worker/CLI agree.

Only known catalog keys are accepted. Values are stored as strings so they can
be fed straight into `Settings.from_env` on the next start, which keeps one
parser (`common/config.py`) as the single source of config types and validation.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from common import config
from service.admin.catalog import SPEC_BY_KEY

_lock = threading.Lock()


def admin_dir() -> Path:
    """The admin state directory inside the shared data mount."""
    return Path(config.SETTINGS.temp_dir).resolve().parent / "admin"


def overrides_path() -> Path:
    return admin_dir() / "overrides.json"


def load() -> dict[str, str]:
    """Read the override mapping; a missing or malformed file is treated as empty."""
    path = overrides_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {
        key: str(value)
        for key, value in raw.items()
        if isinstance(key, str) and key in SPEC_BY_KEY and value is not None
    }


def save(changes: dict[str, str]) -> dict[str, str]:
    """Merge `changes` into the override file atomically and return the result."""
    with _lock:
        current = load()
        for key, value in changes.items():
            if key not in SPEC_BY_KEY:
                raise KeyError(key)
            text = "" if value is None else str(value)
            if text == "":
                current.pop(key, None)  # empty clears an override -> env/default
            else:
                current[key] = text
        path = overrides_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(
            json.dumps(current, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        # Overrides can contain GEMINI_API_KEY / ALERT_WEBHOOK_URL in plaintext
        # so bootstrap can feed them to os.environ on restart; keep the file
        # owner-only on POSIX (no-op on Windows).
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
        return current


def effective_env() -> dict[str, str]:
    """Environment with admin overrides layered on top, for `Settings.from_env`."""
    merged = dict(os.environ)
    merged.update(load())
    return merged


def value_source(key: str) -> str:
    """Where the active value comes from: `override`, `env`, or `default`."""
    overrides = load()
    if key in overrides:
        return "override"
    if key in os.environ and os.environ[key].strip():
        return "env"
    return "default"

"""Effective settings for the running API: `.env` + persisted admin overrides.

`common.config.SETTINGS` is still the import-time baseline used by ingestion and
the watcher. The serving API reads `runtime_settings()` instead so `safe_live`
edits take effect on the next request and restart/rebuild overrides are picked
up when the process starts again.
"""

from __future__ import annotations

import os
import threading

from common import config
from common.config import Settings
from service.admin import overrides
from common.log import configure_logging

log = configure_logging("aisen.admin")

_lock = threading.Lock()
_cache: tuple[Settings, tuple[tuple[str, str], ...], Settings] | None = None


def refresh() -> Settings:
    """Recompute and cache the effective `Settings` from env + overrides."""
    global _cache
    with _lock:
        base = config.SETTINGS
        ov = tuple(sorted(overrides.load().items()))
        try:
            computed = Settings.from_env(overrides.effective_env())
        except ValueError as exc:
            log.error(
                "invalid admin override; keeping baseline settings",
                extra={"event": "admin_override_invalid", "extra_data": {"error": str(exc)}},
            )
            computed = base
        _cache = (computed, ov, base)
        return computed


def runtime_settings() -> Settings:
    """Return the current effective `Settings`, refreshing when inputs changed."""
    base = config.SETTINGS
    ov = tuple(sorted(overrides.load().items()))
    cached = _cache
    if cached is not None and cached[1] == ov and cached[2] is base:
        return cached[0]
    return refresh()


def runtime_env(name: str) -> str:
    """Effective value of an environment-only setting (e.g. Gemini keys)."""
    ov = overrides.load()
    if name in ov:
        return ov[name]
    return os.getenv(name, "")

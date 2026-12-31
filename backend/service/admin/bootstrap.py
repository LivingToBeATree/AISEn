"""Apply persisted admin overrides to `os.environ` before config is imported.

`backend/.env` is loaded by uvicorn `--env-file` or Compose `env_file` before
Python starts. This module runs at the very top of `service/main.py` (and of
the admin worker) so `restart_required` and `rebuild_index` overrides saved
from the dashboard are visible to `common.config.SETTINGS`, `CORSMiddleware`,
`GeminiSummary`, bookkeeping paths and the ingestion CLI on the next start.

Deliberately stdlib + `catalog.py` only: importing `common.config` here would
freeze `SETTINGS` before the overrides are applied.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from service.admin.catalog import SPEC_BY_KEY


def apply_overrides_to_env() -> dict[str, str]:
    """Merge `data/admin/overrides.json` into `os.environ`; return what was applied."""
    temp_dir = os.getenv("TEMP_DIR", "data/temp").strip() or "data/temp"
    path = Path(temp_dir).resolve().parent / "admin" / "overrides.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    applied: dict[str, str] = {}
    for key, value in data.items():
        if key in SPEC_BY_KEY and isinstance(value, str) and value:
            os.environ[key] = value
            applied[key] = value
    return applied

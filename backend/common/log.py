"""Shared structured logging for the API and ingestion pipeline.

Progress convention for long-running work:
- **R1:** Emit recurring progress while long-running loops work, on a wall-clock
  cadence (5 seconds by default), not only after N accepted items. Check the
  cadence on rejected, deleted, unchanged, and accepted records so quiet or
  zero-acceptance workloads remain visibly alive.
- **R2:** When a total is known, progress uses the shared fields `stage`,
  `done`, `total`, `percent`, `rate_per_s`, and `eta_s`. When unknown,
  set `total`, `percent`, and `eta_s` to null and report known counts.
  Counts are integers; rates and durations are seconds-based numbers.
- **R3:** Resume events use the same progress vocabulary, including `done`,
  `total`, `percent`, `rate_per_s`, and `eta_s`; unknown measurements are
  null. Stage completion uses `stage`, `status`, and stage-local
  `duration_s`, measured from that stage's own start. Run duration is a
  separate `run_duration_s` value.
- Put event-specific fields in extra_data, never only in prose. JSON nests them
  under data; text flattens nested fields with dot-separated names.
See backend/AGENTS.md for contributor notes.

The terminal frame remains compact: [timestamp] [LEVEL] [logger]: phrase | k=v.
JSON output is one object per line with a stable envelope.
"""
from __future__ import annotations
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from common.config import SETTINGS

_OWNED = "_aisen_handler"

def _service_name(name: str) -> str:
    parts = name.split(".")
    return parts[1] if parts[0] == "aisen" and len(parts) > 1 else parts[0]

def _event_name(record: logging.LogRecord) -> str:
    explicit = getattr(record, "event", None)
    if explicit:
        return str(explicit)
    # Never derive schema from prose: wording edits must not rename events.
    # The call-site function is stable across message edits and more specific
    # than grouping every message from a service under one severity token.
    function = getattr(record, "funcName", "") or "log"
    return f"{_service_name(record.name)}_{function.lower()}"

def _timestamp(record: logging.LogRecord) -> str:
    return datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds")

def _record_data(record: logging.LogRecord) -> dict[str, Any]:
    data = dict(getattr(record, "extra_data", None) or {})
    for name in ("request_id", "method", "path", "status", "duration_ms", "documents",
                 "stage", "progress", "rate_per_s", "eta_s", "percent", "done", "total"):
        value = getattr(record, name, None)
        if value is not None and name not in data:
            data[name] = value
    return data

def _flatten(value: Any, prefix: str = "") -> list[tuple[str, Any]]:
    if isinstance(value, dict):
        pairs = []
        for key, child in value.items():
            name = f"{prefix}.{key}" if prefix else str(key)
            pairs.extend(_flatten(child, name))
        return pairs
    return [(prefix, value)]

def _json_default(value: Any) -> Any:
    """Serialize filesystem paths while keeping unknown types explicit."""
    if isinstance(value, os.PathLike):
        return os.fspath(value)
    raise TypeError(
        f"Object of type {type(value).__name__} is not JSON serializable"
    )


def _text_value(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=_json_default)

class TextFormatter(logging.Formatter):
    """Compact terminal frame with structured data matching JsonFormatter."""
    def format(self, record: logging.LogRecord) -> str:
        head = f"[{_timestamp(record)}] [{record.levelname}] [{_service_name(record.name)}]: "
        phrase = record.getMessage().replace("\n", " ")
        pairs = [("event", _event_name(record))]
        pairs.extend(_flatten(_record_data(record)))
        if pairs:
            phrase += " | " + ", ".join(f"{k}={_text_value(v)}" for k, v in pairs)
        line = head + phrase
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line

class JsonFormatter(logging.Formatter):
    """One JSON object per line; call-site fields are isolated under data."""
    def format(self, record: logging.LogRecord) -> str:
        payload = {"timestamp": _timestamp(record), "severity": record.levelname,
                   "logger": record.name, "event": _event_name(record),
                   "data": _record_data(record)}
        if record.exc_info:
            payload["data"]["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=_json_default)

def _build_formatter() -> logging.Formatter:
    return JsonFormatter() if SETTINGS.log_format == "json" else TextFormatter()

def configure_logging(service: str) -> logging.Logger:
    """Configure application logging once, then return service's logger."""
    root = logging.getLogger()
    if not any(getattr(h, "_aisen_handler", False) for h in root.handlers):
        formatter = _build_formatter()
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(formatter)
        setattr(stream, "_aisen_handler", True)
        root.addHandler(stream)
        if SETTINGS.log_file:
            path = Path(SETTINGS.log_file)
            path.parent.mkdir(parents=True, exist_ok=True)
            handler = logging.FileHandler(path, encoding="utf-8")
            handler.setFormatter(formatter)
            setattr(handler, "_aisen_handler", True)
            root.addHandler(handler)
    root.setLevel(SETTINGS.log_level)
    return logging.getLogger(service)

"""Pending apply-mode state shown by the admin dashboard."""

from __future__ import annotations

from common.device import concrete_dtype_name
from service.admin import overrides, runtime
from service.admin.catalog import SPEC_BY_KEY

_INDEX_FIELDS = (
    ("EMBEDDING_MODEL", "model_name", "embedding_model"),
    ("EMBED_MAX_SEQ_LENGTH", "embed_max_seq_length", "embed_max_seq_length"),
)


def index_mismatch(collection, settings=None) -> dict | None:
    """Compare configured embedding fields with what the collection was built with.

    Missing collection metadata means unknown, not wrong: only recorded values
    are compared, matching the `/ready` contract in `service/search/readiness.py`.
    """
    s = runtime.runtime_settings() if settings is None else settings
    try:
        metadata = (getattr(collection, "metadata", None) or {}) if collection is not None else {}
    except Exception:  # noqa: BLE001 - admin status must report, not raise
        return None
    diffs: dict[str, dict] = {}
    for key, field, meta_key in _INDEX_FIELDS:
        recorded = metadata.get(meta_key)
        if recorded is not None and recorded != getattr(s, field):
            diffs[key] = {"index": recorded, "configured": getattr(s, field)}
    recorded_dtype = metadata.get("embed_dtype")
    if recorded_dtype:
        resolved = concrete_dtype_name(
            s.embed_dtype, metadata.get("build_device") or "cpu"
        )
        if recorded_dtype != resolved:
            diffs["EMBED_DTYPE"] = {"index": recorded_dtype, "configured": resolved}
    return diffs or None


def admin_status(collection=None) -> dict:
    """Pending restart/rebuild actions, index mismatch, and active job (later)."""
    current = overrides.load()
    pending_restart = sorted(
        key for key in current
        if key in SPEC_BY_KEY and SPEC_BY_KEY[key].risk == "restart_required"
    )
    pending_rebuild = sorted(
        key for key in current
        if key in SPEC_BY_KEY and SPEC_BY_KEY[key].risk == "rebuild_index"
    )
    mismatch = index_mismatch(collection)
    return {
        "pending_restart": pending_restart,
        "pending_rebuild": pending_rebuild,
        "index_mismatch": mismatch,
        "requires_restart": bool(pending_restart),
        "requires_rebuild": bool(pending_rebuild or mismatch),
        "active_job": None,
    }

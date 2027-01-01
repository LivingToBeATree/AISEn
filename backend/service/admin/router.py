"""Admin authentication and settings endpoints."""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from common.config import Settings
from service.admin.auth import (
    SESSION_COOKIE,
    AdminAuthError,
    admin_configured,
    authenticate,
    check_origin,
    clear_session_cookie,
    login_limiter,
    log,
    require_admin,
    sessions,
    set_session_cookie,
)
from service.admin.catalog import (
    ACTION_BY_KEY,
    RISK_LEVELS,
    SETTINGS_CATALOG,
    SPEC_BY_KEY,
    catalog_payload,
)
from service.admin import audit, jobs, overrides, runtime
from service.admin.status import admin_status
from service.admin.validation import SettingsValidationError, coerce_value
from service.jsonapi.errors import error_response

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


class LoginRequest(BaseModel):
    username: str
    password: str


class SettingUpdate(BaseModel):
    key: str
    value: Any = None
    reset: bool = False


class JobRequest(BaseModel):
    action: str
    confirm_token: str


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/login")
async def login(request: Request, body: LoginRequest) -> JSONResponse:
    """Start an admin session and set an HttpOnly cookie."""
    request_id = getattr(request.state, "request_id", "-")
    check_origin(request)
    if not admin_configured():
        raise AdminAuthError(
            503, "admin_not_configured", "Admin belum dikonfigurasi pada server."
        )
    allowed, retry_after = login_limiter.check(_client_ip(request))
    if not allowed:
        return error_response(
            429,
            "rate_limited",
            "Too Many Requests",
            "Terlalu banyak percobaan masuk. Coba lagi nanti.",
            None,
            request_id,
            {"Retry-After": str(retry_after or 60)},
        )
    if not authenticate(body.username, body.password):
        audit.record(
            "login", actor=body.username, outcome="failed",
            request_id=request_id, detail="invalid_credentials",
        )
        log.warning(
            "admin login failed",
            extra={"event": "admin_login_failed", "extra_data": {
                "request_id": request_id,
                "client_ip": _client_ip(request),
            }},
        )
        return error_response(
            401,
            "invalid_credentials",
            "Unauthorized",
            "Username atau kata sandi salah.",
            None,
            request_id,
        )
    token = sessions.create(body.username)
    audit.record("login", actor=body.username, request_id=request_id)
    log.info(
        "admin login succeeded",
        extra={"event": "admin_login_succeeded", "extra_data": {
            "request_id": request_id,
            "username": body.username,
            "client_ip": _client_ip(request),
        }},
    )
    response = JSONResponse({"status": "ok", "username": body.username})
    set_session_cookie(response, request, token)
    return response


@router.post("/logout")
async def logout(
    request: Request, username: str = Depends(require_admin)
) -> JSONResponse:
    """Revoke the current session in this process and clear its cookie."""
    request_id = getattr(request.state, "request_id", "-")
    sessions.delete(request.cookies.get(SESSION_COOKIE))
    audit.record("logout", actor=username, request_id=request_id)
    log.info(
        "admin logout",
        extra={"event": "admin_logout", "extra_data": {
            "request_id": request_id,
            "username": username,
        }},
    )
    response = JSONResponse({"status": "ok"})
    clear_session_cookie(response, request)
    return response


@router.get("/me")
async def me(username: str = Depends(require_admin)) -> dict:
    """Return the current admin identity, or 401 when not signed in."""
    return {"username": username}


@router.get("/catalog")
async def catalog(username: str = Depends(require_admin)) -> dict:
    """Return the single source of setting/action guidance rendered by the UI."""
    return catalog_payload()


def _current_value(spec) -> Any:
    """Value for a non-secret setting, serialised for JSON."""
    if spec.field is not None:
        value = getattr(runtime.runtime_settings(), spec.field)
    else:
        value = runtime.runtime_env(spec.key)
    if isinstance(value, tuple):
        return ", ".join(value)
    return value


@router.get("/settings")
async def get_settings(username: str = Depends(require_admin)) -> dict:
    """Return current values and sources; secrets only as `configured`."""
    current_overrides = overrides.load()
    entries: dict[str, dict] = {}
    for spec in SETTINGS_CATALOG:
        source = (
            "override"
            if spec.key in current_overrides
            else "env"
            if os.getenv(spec.key, "").strip()
            else "default"
        )
        if spec.secret:
            entries[spec.key] = {
                "configured": bool(runtime.runtime_env(spec.key)),
                "source": source,
                "apply_mode": spec.risk,
            }
        else:
            entries[spec.key] = {
                "value": _current_value(spec),
                "source": source,
                "apply_mode": spec.risk,
            }
    return {"settings": entries}


@router.get("/status")
async def status(request: Request, username: str = Depends(require_admin)) -> dict:
    """Pending restart/rebuild actions, index mismatch, and active job."""
    payload = admin_status(getattr(request.app.state, "collection", None))
    payload["active_job"] = jobs.active_job()
    return payload


@router.get("/audit")
async def get_audit(
    limit: int = Query(100, ge=1, le=500),
    action: str | None = None,
    actor: str | None = None,
    username: str = Depends(require_admin),
) -> dict:
    """Newest-first append-only history of who changed what."""
    return {"events": audit.list_events(limit, action=action, actor=actor)}


@router.get("/jobs")
async def list_jobs(username: str = Depends(require_admin)) -> dict:
    """Recent heavy jobs, newest first."""
    return {"jobs": jobs.list_jobs()}


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: str, request: Request, username: str = Depends(require_admin)
) -> JSONResponse:
    """One job record, or 404 when the id is unknown."""
    record = jobs.get_job(job_id)
    if record is None:
        return error_response(
            404, "job_not_found", "Not Found",
            "Job tidak ditemukan.", None,
            getattr(request.state, "request_id", "-"),
        )
    return JSONResponse(record)


@router.post("/jobs")
async def create_job(
    request: Request,
    body: JobRequest,
    username: str = Depends(require_admin),
) -> JSONResponse:
    """Enqueue a destructive/heavy job after typed confirmation; single writer only."""
    request_id = getattr(request.state, "request_id", "-")
    spec = ACTION_BY_KEY.get(body.action)
    if spec is None:
        audit.record(
            "job_enqueued", actor=username, outcome="failed", key=body.action,
            request_id=request_id, detail="unknown_action",
        )
        return error_response(
            404, "unknown_action", "Not Found",
            "Aksi tidak dikenal.", {"pointer": "/action"}, request_id,
        )
    if body.confirm_token != spec.confirm_phrase:
        audit.record(
            "job_enqueued", actor=username, outcome="failed", key=body.action,
            request_id=request_id, detail="confirmation_required",
        )
        return error_response(
            422, "confirmation_required", "Unprocessable Entity",
            f"Konfirmasi harus tepat: ketik '{spec.confirm_phrase}'.",
            {"pointer": "/confirm_token"}, request_id,
        )
    holder = jobs.lock_holder()
    try:
        record = jobs.enqueue(body.action, username, body.confirm_token)
    except RuntimeError:
        active = jobs.active_job()
        detail = "Sedang ada job berat berjalan; tunggu hingga selesai."
        if active:
            detail = (
                f"Job {active['id']} ({active['status']}) sedang berjalan; "
                "tunggu hingga selesai."
            )
        if holder:
            detail += f" Pemegang kunci: {holder}."
        audit.record(
            "job_enqueued", actor=username, outcome="failed", key=body.action,
            job_id=active["id"] if active else None,
            request_id=request_id, detail="job_in_progress",
        )
        return error_response(
            409, "job_in_progress", "Conflict", detail, None, request_id,
        )
    audit.record(
        "job_enqueued", actor=username, key=record["action"],
        job_id=record["id"], request_id=request_id,
    )
    log.info(
        "admin job enqueued",
        extra={"event": "admin_job_enqueued", "extra_data": {
            "request_id": request_id,
            "username": username,
            "job_id": record["id"],
            "action": record["action"],
        }},
    )
    return JSONResponse(status_code=202, content={"status": "queued", "job": record})


@router.put("/settings")
async def put_setting(
    request: Request,
    body: SettingUpdate,
    username: str = Depends(require_admin),
) -> JSONResponse:
    """Save an override; apply `safe_live` now and signal restart/rebuild otherwise."""
    request_id = getattr(request.state, "request_id", "-")
    spec = SPEC_BY_KEY.get(body.key)
    if spec is None:
        audit.record(
            "setting_changed", actor=username, outcome="failed", key=body.key,
            request_id=request_id, detail="unknown_setting",
        )
        return error_response(
            404, "unknown_setting", "Not Found",
            "Setelan tidak dikenal.", None, request_id,
        )
    if spec.risk == "destructive":
        audit.record(
            "setting_changed", actor=username, outcome="failed", key=body.key,
            request_id=request_id, detail="apply_mode_not_allowed",
        )
        return error_response(
            409,
            "apply_mode_not_allowed",
            "Conflict",
            f"{spec.label} membutuhkan konfirmasi aksi berat, bukan PUT /settings.",
            {"pointer": "/key"},
            request_id,
        )
    if body.reset:
        coerced = ""  # clears the override -> falls back to .env / default
    else:
        try:
            coerced = coerce_value(spec, body.value)
        except SettingsValidationError as exc:
            audit.record(
                "setting_changed", actor=username, outcome="failed", key=body.key,
                request_id=request_id, detail=str(exc),
            )
            return error_response(
                422, "invalid_setting_value", "Unprocessable Entity",
                str(exc), {"pointer": "/value"}, request_id,
            )

    # Preflight the full candidate configuration before writing anything:
    # combined overrides can conflict even when each edit is individually valid,
    # and a bad TZ / device / window would make the next API start fail.
    if not body.reset:
        candidate_env = dict(os.environ)
        candidate_env.update(overrides.load())
        candidate_env[spec.key] = coerced
        try:
            Settings.from_env(candidate_env)
        except ValueError as exc:
            restart_key = spec.risk != "safe_live"
            audit.record(
                "setting_changed", actor=username, outcome="failed", key=body.key,
                request_id=request_id, detail=str(exc),
            )
            return error_response(
                422,
                "restart_preflight_failed" if restart_key else "invalid_configuration",
                "Unprocessable Entity",
                f"Perubahan ini akan membuat API gagal saat restart: {exc}"
                if restart_key
                else str(exc),
                {"pointer": "/value"},
                request_id,
            )

    before = "<redacted>" if spec.secret else _current_value(spec)
    overrides.save({spec.key: coerced})
    runtime.refresh()
    applied = spec.risk == "safe_live"
    requires = (
        None
        if applied
        else "restart" if spec.risk == "restart_required" else "rebuild_index"
    )
    after = "<redacted>" if spec.secret else _current_value(spec)
    audit.record(
        "setting_changed", actor=username, key=spec.key,
        before=before, after=after, request_id=request_id,
        detail="reset" if body.reset else spec.risk,
    )
    log.info(
        "admin setting changed",
        extra={"event": "admin_setting_changed", "extra_data": {
            "request_id": request_id,
            "username": username,
            "key": spec.key,
            "risk": spec.risk,
            "before": before,
            "after": after,
        }},
    )
    if body.reset:
        message = "Penimpaan admin dihapus; nilai kembali ke .env / bawaan."
    elif applied:
        message = "Perubahan langsung berlaku."
    elif requires == "restart":
        message = "Tersimpan. Restart API diperlukan agar perubahan berlaku."
    else:
        message = (
            "Tersimpan. Rebuild index penuh diperlukan agar vektor sesuai "
            "dengan konfigurasi baru."
        )
    payload = {
        "status": "ok",
        "key": spec.key,
        "risk": spec.risk,
        "risk_label": RISK_LEVELS[spec.risk],
        "applied": applied,
        "requires": requires,
        "guidance": spec.effect,
        "message": message,
    }
    if spec.secret:
        payload["configured"] = bool(runtime.runtime_env(spec.key))
    else:
        payload["value"] = after
    return JSONResponse(payload)

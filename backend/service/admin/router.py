"""Admin authentication endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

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
from service.jsonapi.errors import error_response

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


class LoginRequest(BaseModel):
    username: str
    password: str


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

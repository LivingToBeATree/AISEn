"""Session authentication for `/api/v1/admin/*`.

Admin credentials live in the environment (`ADMIN_USERNAME`,
`ADMIN_PASSWORD_HASH`), read per call like the optional Gemini keys so tests can
set and clear them without reloading `common.config.SETTINGS`. The password hash
is a stdlib scrypt string: `scrypt$<salt_hex>$<hash_hex>`. Generate one with
`python -m service.admin.auth` from `backend/`.

Sessions are in-memory bearer cookies: a random token maps to a username with a
fixed expiry. Losing the process logs everyone out, which is the desired fail-
closed behaviour for a prototype admin panel. Cookies are `HttpOnly` and
`SameSite=Strict`; state-changing requests also check `Origin` when present.
"""

from __future__ import annotations

import getpass
import hashlib
import hmac
import os
import secrets
import threading
import time
from urllib.parse import urlparse

from fastapi import Request
from fastapi.responses import JSONResponse

from common.config import SETTINGS
from common.log import configure_logging
from service.search.ratelimit import SlidingWindowLimiter

log = configure_logging("aisen.admin")

SESSION_COOKIE = "aisen_admin_session"
SESSION_TTL_SECONDS = 8 * 3600
LOGIN_LIMIT_PER_MINUTE = 8
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


class AdminAuthError(Exception):
    """An auth or CSRF failure rendered as a JSON:API error envelope."""

    def __init__(self, status_code: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail


def hash_password(password: str, salt: bytes | None = None) -> str:
    """Return a `scrypt$<salt>$<hash>` string for `ADMIN_PASSWORD_HASH`."""
    salt = secrets.token_bytes(16) if salt is None else salt
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${salt.hex()}${derived.hex()}"


def _parse_hash(stored: str | None) -> tuple[bytes, bytes] | None:
    """Parse a `scrypt$<salt_hex>$<hash_hex>` string, or None if malformed."""
    if not stored:
        return None
    try:
        scheme, salt_hex, hash_hex = stored.strip().split("$")
        if scheme != "scrypt":
            return None
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        if len(salt) != 16 or len(expected) != _SCRYPT_DKLEN:
            return None
    except (ValueError, AttributeError):
        return None
    return salt, expected


def verify_password(password: str, stored: str) -> bool:
    """Constant-time verification of a `hash_password` string."""
    parsed = _parse_hash(stored)
    if parsed is None:
        return False
    salt, expected = parsed
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=len(expected),
    )
    return hmac.compare_digest(derived, expected)


def admin_configured() -> bool:
    """Whether the username and a well-formed scrypt hash are configured.

    A malformed `ADMIN_PASSWORD_HASH` fails closed as `503 admin_not_configured`
    instead of letting every login return a misleading `invalid_credentials`.
    """
    return bool(
        os.getenv("ADMIN_USERNAME") and _parse_hash(os.getenv("ADMIN_PASSWORD_HASH"))
    )


def authenticate(username: str, password: str) -> bool:
    """Verify credentials; always false when admin auth is not configured."""
    configured_user = os.getenv("ADMIN_USERNAME")
    configured_hash = os.getenv("ADMIN_PASSWORD_HASH")
    if not configured_user or not configured_hash:
        return False
    return hmac.compare_digest(username, configured_user) and verify_password(
        password, configured_hash
    )


class _SessionStore:
    """Process-local session map with expiry pruning under a lock."""

    def __init__(self) -> None:
        self._sessions: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def create(self, username: str) -> str:
        token = secrets.token_urlsafe(32)
        expires = time.monotonic() + SESSION_TTL_SECONDS
        with self._lock:
            self._prune()
            self._sessions[token] = (username, expires)
        return token

    def username(self, token: str | None) -> str | None:
        if not token:
            return None
        with self._lock:
            self._prune()
            entry = self._sessions.get(token)
            return entry[0] if entry is not None else None

    def delete(self, token: str | None) -> None:
        if not token:
            return
        with self._lock:
            self._sessions.pop(token, None)

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()

    def _prune(self) -> None:
        now = time.monotonic()
        expired = [token for token, (_, until) in self._sessions.items() if until <= now]
        for token in expired:
            del self._sessions[token]


sessions = _SessionStore()
login_limiter = SlidingWindowLimiter(LOGIN_LIMIT_PER_MINUTE)


def check_origin(request: Request) -> None:
    """Reject cross-origin state-changing requests when an `Origin` is sent.

    `SameSite=Strict` already keeps the cookie off cross-site requests; this is
    the second check for the local dev server, where the UI and API are on
    different ports of the same site. Behind a TLS proxy, list the public admin
    origin in `CORS_ALLOW_ORIGINS`; `X-Forwarded-Host` is not trusted here.
    """
    if request.method not in _UNSAFE_METHODS:
        return
    origin = request.headers.get("origin")
    if not origin:
        return
    parsed = urlparse(origin)
    same_site = (
        parsed.hostname is not None
        and parsed.hostname == request.url.hostname
        and (parsed.port or (443 if parsed.scheme == "https" else 80))
        == (request.url.port or (443 if request.url.scheme == "https" else 80))
    )
    if same_site or origin in SETTINGS.cors_allow_origins:
        return
    raise AdminAuthError(403, "origin_not_allowed", "Origin tidak diizinkan.")


def require_admin(request: Request) -> str:
    """FastAPI dependency: return the authenticated admin's username or fail."""
    if not admin_configured():
        raise AdminAuthError(
            503, "admin_not_configured", "Admin belum dikonfigurasi pada server."
        )
    check_origin(request)
    username = sessions.username(request.cookies.get(SESSION_COOKIE))
    if username is None:
        log.warning(
            "admin request refused",
            extra={"event": "admin_unauthorized", "extra_data": {
                "request_id": getattr(request.state, "request_id", "-"),
                "path": request.url.path,
            }},
        )
        raise AdminAuthError(401, "unauthorized", "Silakan masuk sebagai admin.")
    return username


def _cookie_secure(request: Request) -> bool:
    """Whether the session cookie must carry `Secure`.

    Behind a TLS-terminating reverse proxy uvicorn sees HTTP, so also honour
    `X-Forwarded-Proto: https` and `ADMIN_COOKIE_SECURE=1`. `X-Forwarded-Host`
    is deliberately *not* trusted by `check_origin`: it is client-spoofable
    unless a trusted proxy overwrites it, and `CORS_ALLOW_ORIGINS` is the
    explicit allowlist for a public admin origin.
    """
    forced = os.getenv("ADMIN_COOKIE_SECURE", "").strip().lower() in {
        "1", "true", "yes",
    }
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return forced or request.url.scheme == "https" or forwarded == "https"


def set_session_cookie(response: JSONResponse, request: Request, token: str) -> None:
    """Attach the session cookie; `Secure` on HTTPS or when explicitly forced."""
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_TTL_SECONDS,
        path="/",
        httponly=True,
        samesite="strict",
        secure=_cookie_secure(request),
    )


def clear_session_cookie(response: JSONResponse, request: Request) -> None:
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        samesite="strict",
        secure=_cookie_secure(request),
    )


def _main() -> None:
    print(hash_password(getpass.getpass("Admin password: ")))


if __name__ == "__main__":
    _main()

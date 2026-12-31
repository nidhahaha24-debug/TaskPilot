"""Authentication, session signing, CSRF origin checks, and MCP token auth for TaskPilot.

Uses Python standard library primitives (hmac, hashlib, base64, secrets) and
FastMCP's built-in TokenVerifier interface — zero extra dependencies and zero AI calls.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

from fastapi import HTTPException, Request, status
from fastapi.responses import Response
from fastmcp.server.auth import AccessToken, TokenVerifier

SESSION_COOKIE_NAME = "taskpilot_session"
_TRUE_VALUES = {"1", "true", "yes", "on"}
_SCRYPT_PREFIX = "scrypt"


class AuthConfigError(RuntimeError):
    """Raised when authentication settings are missing or unsafe."""


class WebAuthRequired(Exception):
    """Raised by web routes when an unauthenticated user hits a protected page."""

    def __init__(self, next_url: str, *, is_get: bool = True) -> None:
        super().__init__("Authentication required.")
        self.next_url = next_url
        self.is_get = is_get


@dataclass(frozen=True)
class AuthSettings:
    app_env: str
    auth_enabled: bool
    admin_username: str
    admin_password: str
    admin_password_hash: str
    session_secret: str
    mcp_api_token: str
    api_token: str
    session_cookie_secure: bool
    session_max_age_seconds: int


def _parse_bool(raw: str | None, *, default: bool = False) -> bool:
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in _TRUE_VALUES


def load_auth_settings() -> AuthSettings:
    """Read authentication configuration dynamically from environment variables."""
    app_env = os.getenv("APP_ENV", "development").strip().lower() or "development"
    auth_enabled = _parse_bool(os.getenv("AUTH_ENABLED"), default=False)
    secure_default = app_env == "production"
    max_age_raw = os.getenv("SESSION_MAX_AGE_SECONDS", "28800").strip()
    try:
        max_age = max(300, int(max_age_raw))
    except ValueError:
        max_age = 28800

    return AuthSettings(
        app_env=app_env,
        auth_enabled=auth_enabled,
        admin_username=os.getenv("ADMIN_USERNAME", "admin").strip() or "admin",
        admin_password=os.getenv("ADMIN_PASSWORD", ""),
        admin_password_hash=os.getenv("ADMIN_PASSWORD_HASH", "").strip(),
        session_secret=os.getenv("SESSION_SECRET", ""),
        mcp_api_token=os.getenv("MCP_API_TOKEN", "").strip(),
        api_token=os.getenv("API_TOKEN", "").strip(),
        session_cookie_secure=_parse_bool(
            os.getenv("SESSION_COOKIE_SECURE"), default=secure_default
        ),
        session_max_age_seconds=max_age,
    )


def validate_auth_settings(settings: AuthSettings | None = None) -> AuthSettings:
    """Fail closed when production disables auth or required secrets are missing."""
    cfg = settings or load_auth_settings()
    errors: list[str] = []

    if cfg.app_env == "production" and not cfg.auth_enabled:
        errors.append("AUTH_ENABLED must be true when APP_ENV=production.")

    if cfg.auth_enabled:
        if not cfg.admin_username:
            errors.append("ADMIN_USERNAME must not be empty when AUTH_ENABLED=true.")
        if not cfg.admin_password and not cfg.admin_password_hash:
            errors.append(
                "Set ADMIN_PASSWORD_HASH (recommended) or ADMIN_PASSWORD when AUTH_ENABLED=true."
            )
        if cfg.admin_password_hash and not _is_valid_scrypt_hash(cfg.admin_password_hash):
            errors.append(
                "ADMIN_PASSWORD_HASH must be in format 'scrypt$<n>$<r>$<p>$<salt_b64>$<hash_b64>'."
            )
        if len(cfg.session_secret) < 32:
            errors.append("SESSION_SECRET must be at least 32 characters when AUTH_ENABLED=true.")
        if len(cfg.mcp_api_token) < 24:
            errors.append("MCP_API_TOKEN must be at least 24 characters when AUTH_ENABLED=true.")
        if cfg.api_token and len(cfg.api_token) < 24:
            errors.append("API_TOKEN must be at least 24 characters when set.")

    if errors:
        raise AuthConfigError("Invalid TaskPilot authentication configuration: " + " ".join(errors))

    return cfg


# ---------------------------------------------------------------------------
# Password hashing & verification (stdlib scrypt + constant-time compare)
# ---------------------------------------------------------------------------


def hash_password(password: str, *, n: int = 16384, r: int = 8, p: int = 1) -> str:
    """Generate a portable scrypt password hash suitable for ADMIN_PASSWORD_HASH."""
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    salt_b64 = base64.urlsafe_b64encode(salt).decode("ascii")
    hash_b64 = base64.urlsafe_b64encode(derived).decode("ascii")
    return f"{_SCRYPT_PREFIX}${n}${r}${p}${salt_b64}${hash_b64}"


def _is_valid_scrypt_hash(encoded: str) -> bool:
    parts = encoded.split("$")
    if len(parts) != 6 or parts[0] != _SCRYPT_PREFIX:
        return False
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        if n <= 0 or r <= 0 or p <= 0:
            return False
        base64.urlsafe_b64decode(parts[4].encode("ascii"))
        base64.urlsafe_b64decode(parts[5].encode("ascii"))
    except Exception:
        return False
    return True


def _verify_scrypt_password(password: str, encoded: str) -> bool:
    parts = encoded.split("$")
    if len(parts) != 6 or parts[0] != _SCRYPT_PREFIX:
        return False
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt = base64.urlsafe_b64decode(parts[4].encode("ascii"))
        expected = base64.urlsafe_b64decode(parts[5].encode("ascii"))
        derived = hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=len(expected)
        )
    except Exception:
        return False
    return hmac.compare_digest(derived, expected)


def verify_admin_credentials(
    username: str, password: str, settings: AuthSettings | None = None
) -> bool:
    """Verify submitted username and password in constant time."""
    cfg = settings or load_auth_settings()
    if not cfg.auth_enabled:
        return False

    user_ok = hmac.compare_digest(username.encode("utf-8"), cfg.admin_username.encode("utf-8"))
    if cfg.admin_password_hash:
        pw_ok = _verify_scrypt_password(password, cfg.admin_password_hash)
    elif cfg.admin_password:
        pw_ok = hmac.compare_digest(password.encode("utf-8"), cfg.admin_password.encode("utf-8"))
    else:
        pw_ok = False
    return user_ok and pw_ok


# ---------------------------------------------------------------------------
# Signed stateless session cookies (HMAC-SHA256)
# ---------------------------------------------------------------------------


def _b64_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def create_session_token(username: str, settings: AuthSettings | None = None) -> str:
    """Create a signed session token containing username and expiry."""
    cfg = settings or load_auth_settings()
    now = int(time.time())
    payload = {"sub": username, "iat": now, "exp": now + cfg.session_max_age_seconds}
    payload_b64 = _b64_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(
        cfg.session_secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{payload_b64}.{_b64_encode(sig)}"


def verify_session_token(token: str | None, settings: AuthSettings | None = None) -> str | None:
    """Return username if the session cookie token is authentic and unexpired."""
    if not token or "." not in token:
        return None
    cfg = settings or load_auth_settings()
    if not cfg.session_secret:
        return None

    parts = token.split(".", 1)
    if len(parts) != 2:
        return None
    payload_b64, sig_b64 = parts

    expected_sig = hmac.new(
        cfg.session_secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256
    ).digest()
    expected_b64 = _b64_encode(expected_sig)
    if not hmac.compare_digest(sig_b64.encode("ascii"), expected_b64.encode("ascii")):
        return None

    try:
        payload = json.loads(_b64_decode(payload_b64).decode("utf-8"))
    except Exception:
        return None

    exp = payload.get("exp")
    sub = payload.get("sub")
    if not isinstance(exp, int) or exp <= int(time.time()):
        return None
    if not isinstance(sub, str) or not hmac.compare_digest(
        sub.encode("utf-8"), cfg.admin_username.encode("utf-8")
    ):
        return None
    return sub


def set_session_cookie(response: Response, username: str, settings: AuthSettings | None = None) -> None:
    """Attach a signed HttpOnly SameSite=Lax session cookie to a response."""
    cfg = settings or load_auth_settings()
    token = create_session_token(username, cfg)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=cfg.session_max_age_seconds,
        httponly=True,
        samesite="lax",
        secure=cfg.session_cookie_secure,
        path="/",
    )


def clear_session_cookie(response: Response, settings: AuthSettings | None = None) -> None:
    """Expire and remove the session cookie."""
    cfg = settings or load_auth_settings()
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=cfg.session_cookie_secure,
    )


# ---------------------------------------------------------------------------
# Redirect & CSRF origin helpers
# ---------------------------------------------------------------------------


def safe_next_url(raw: str | None, *, fallback: str = "/") -> str:
    """Allow only local relative paths to prevent open redirects."""
    if not raw:
        return fallback
    cleaned = raw.strip()
    if (
        not cleaned.startswith("/")
        or cleaned.startswith("//")
        or "\\" in cleaned
        or "\r" in cleaned
        or "\n" in cleaned
    ):
        return fallback
    parsed = urlsplit(cleaned)
    if parsed.scheme or parsed.netloc:
        return fallback
    if parsed.path in ("/login", "/logout"):
        return fallback
    return cleaned


def login_redirect_url(next_url: str | None) -> str:
    safe = safe_next_url(next_url)
    if safe == "/":
        return "/login"
    return f"/login?next={quote(safe, safe='/')}"


def verify_same_origin(request: Request) -> None:
    """Reject cross-origin browser form submissions using Origin/Referer checks."""
    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    expected_host = (request.headers.get("host") or request.url.netloc).strip().lower()

    if origin is not None:
        origin_clean = origin.strip().lower()
        if origin_clean == "null":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-origin request rejected.",
            )
        origin_host = urlsplit(origin_clean).netloc.lower()
        if not origin_host or origin_host != expected_host:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-origin request rejected.",
            )
        return

    if referer is not None:
        referer_host = urlsplit(referer.strip().lower()).netloc.lower()
        if not referer_host or referer_host != expected_host:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-origin request rejected.",
            )


# ---------------------------------------------------------------------------
# Bearer token helpers & FastMCP TokenVerifier
# ---------------------------------------------------------------------------


def _extract_bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization")
    if not header:
        return None
    scheme, _, credentials = header.partition(" ")
    if scheme.lower() != "bearer":
        return None
    token = credentials.strip()
    return token or None


def is_valid_api_bearer_token(token: str | None, settings: AuthSettings | None = None) -> bool:
    """Check whether token matches API_TOKEN (if set) or MCP_API_TOKEN."""
    if not token:
        return False
    cfg = settings or load_auth_settings()
    token_bytes = token.encode("utf-8")
    valid = False
    if cfg.mcp_api_token:
        valid = hmac.compare_digest(token_bytes, cfg.mcp_api_token.encode("utf-8")) or valid
    if cfg.api_token:
        valid = hmac.compare_digest(token_bytes, cfg.api_token.encode("utf-8")) or valid
    return valid


def is_valid_mcp_token(token: str | None, settings: AuthSettings | None = None) -> bool:
    """Check whether token matches MCP_API_TOKEN using constant-time comparison."""
    if not token:
        return False
    cfg = settings or load_auth_settings()
    if not cfg.mcp_api_token:
        return False
    return hmac.compare_digest(token.encode("utf-8"), cfg.mcp_api_token.encode("utf-8"))


class BearerTokenVerifier(TokenVerifier):
    """FastMCP TokenVerifier validating Authorization: Bearer <MCP_API_TOKEN>."""

    def __init__(self, expected_token: str) -> None:
        super().__init__()
        self._expected_token = expected_token

    async def verify_token(self, token: str) -> AccessToken | None:
        if not token or not self._expected_token:
            return None
        if not hmac.compare_digest(
            token.encode("utf-8"), self._expected_token.encode("utf-8")
        ):
            return None
        return AccessToken(
            token=token,
            client_id="taskpilot-mcp-client",
            scopes=["tasks:read", "tasks:write"],
            subject="mcp-client",
        )


def build_mcp_auth_provider(settings: AuthSettings | None = None) -> TokenVerifier | None:
    """Return a FastMCP TokenVerifier when auth is enabled, else None."""
    cfg = settings or load_auth_settings()
    if not cfg.auth_enabled:
        return None
    return BearerTokenVerifier(cfg.mcp_api_token)


# ---------------------------------------------------------------------------
# FastAPI dependencies
# ---------------------------------------------------------------------------


def require_web_auth(request: Request) -> str:
    """Protect server-rendered web pages and form actions."""
    cfg = load_auth_settings()
    if not cfg.auth_enabled:
        return "local-dev"

    token = request.cookies.get(SESSION_COOKIE_NAME)
    username = verify_session_token(token, cfg)
    if username is None:
        if request.method.upper() in ("GET", "HEAD"):
            target = request.url.path
            if request.url.query:
                target = f"{target}?{request.url.query}"
            raise WebAuthRequired(safe_next_url(target), is_get=True)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )

    if request.method.upper() not in ("GET", "HEAD", "OPTIONS"):
        verify_same_origin(request)

    return username


def require_api_auth(request: Request) -> str:
    """Protect REST API endpoints via Bearer token or valid web session cookie."""
    cfg = load_auth_settings()
    if not cfg.auth_enabled:
        return "local-dev"

    bearer = _extract_bearer_token(request)
    if bearer and is_valid_api_bearer_token(bearer, cfg):
        return "api-bearer"

    session_user = verify_session_token(request.cookies.get(SESSION_COOKIE_NAME), cfg)
    if session_user is not None:
        if request.method.upper() not in ("GET", "HEAD", "OPTIONS") and bearer is None:
            verify_same_origin(request)
        return session_user

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required.",
        headers={"WWW-Authenticate": "Bearer"},
    )

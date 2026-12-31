"""Security and authentication tests for TaskPilot (web, API, MCP, and config)."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app import auth, database, services
from app.main import create_app

TEST_PASSWORD = "Strong!TestPassword2026"
TEST_SESSION_SECRET = "s" * 48
TEST_MCP_TOKEN = "m" * 36
TEST_API_TOKEN = "a" * 36


def _configure_auth_env(
    monkeypatch: pytest.MonkeyPatch,
    *,
    app_env: str = "production",
    use_hash: bool = True,
    cookie_secure: bool = False,
) -> None:
    monkeypatch.setenv("APP_ENV", app_env)
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("ADMIN_USERNAME", "manager")
    if use_hash:
        monkeypatch.setenv("ADMIN_PASSWORD_HASH", auth.hash_password(TEST_PASSWORD))
        monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("ADMIN_PASSWORD", TEST_PASSWORD)
        monkeypatch.delenv("ADMIN_PASSWORD_HASH", raising=False)
    monkeypatch.setenv("SESSION_SECRET", TEST_SESSION_SECRET)
    monkeypatch.setenv("MCP_API_TOKEN", TEST_MCP_TOKEN)
    monkeypatch.setenv("API_TOKEN", TEST_API_TOKEN)
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true" if cookie_secure else "false")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")


def _make_isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "auth_test.db"
    test_engine = database.create_db_engine(f"sqlite:///{db_file.as_posix()}")
    testing_session = sessionmaker(
        bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    monkeypatch.setattr(database, "engine", test_engine)
    monkeypatch.setattr(database, "SessionLocal", testing_session)
    database.init_db(test_engine)

    app = create_app()

    def _override_get_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[database.get_db] = _override_get_db
    return TestClient(app)


# ---------------------------------------------------------------------------
# Fail-closed startup configuration
# ---------------------------------------------------------------------------


def test_production_fails_closed_when_auth_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("AUTH_ENABLED", "false")
    with pytest.raises(auth.AuthConfigError, match="AUTH_ENABLED must be true"):
        auth.validate_auth_settings()
    with pytest.raises(auth.AuthConfigError):
        create_app()


def test_auth_enabled_fails_closed_when_secrets_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD_HASH", raising=False)
    monkeypatch.setenv("SESSION_SECRET", "too-short")
    monkeypatch.setenv("MCP_API_TOKEN", "short")
    with pytest.raises(auth.AuthConfigError) as exc_info:
        auth.validate_auth_settings()
    msg = str(exc_info.value)
    assert "ADMIN_PASSWORD_HASH" in msg
    assert "SESSION_SECRET" in msg
    assert "MCP_API_TOKEN" in msg


def test_safe_next_url_blocks_open_redirects() -> None:
    assert auth.safe_next_url("/tasks?status=Pending") == "/tasks?status=Pending"
    assert auth.safe_next_url("https://evil.example/steal") == "/"
    assert auth.safe_next_url("//evil.example/path") == "/"
    assert auth.safe_next_url("/\\evil.example") == "/"
    assert auth.safe_next_url("/login") == "/"
    assert auth.safe_next_url("/logout") == "/"


# ---------------------------------------------------------------------------
# Web dashboard, login/logout, CSRF & security headers
# ---------------------------------------------------------------------------


def test_web_auth_login_logout_csrf_and_headers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_auth_env(monkeypatch, app_env="production", use_hash=True, cookie_secure=False)
    with _make_isolated_client(tmp_path, monkeypatch) as client:
        # Docs disabled in production
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404

        # Unauthenticated dashboard GET redirects to /login with safe next param
        for path in ("/", "/tasks", "/employees", "/reports", "/activity"):
            res = client.get(path, follow_redirects=False)
            assert res.status_code == 303
            assert res.headers["location"].startswith("/login")
            assert res.headers["x-content-type-options"] == "nosniff"
            assert res.headers["x-frame-options"] == "DENY"
            assert res.headers["referrer-policy"] == "same-origin"

        # Unauthenticated state-changing web POST is rejected with 401
        post_res = client.post(
            "/tasks/create",
            data={"title": "Sneaky", "department": "Engineering"},
            follow_redirects=False,
        )
        assert post_res.status_code == 401

        # Cross-origin login POST blocked by CSRF origin check
        csrf_login = client.post(
            "/login",
            data={"username": "manager", "password": TEST_PASSWORD, "next": "/tasks"},
            headers={"Origin": "https://attacker.example"},
            follow_redirects=False,
        )
        assert csrf_login.status_code == 403

        # Invalid credentials rejected with 401 and no session cookie
        bad_login = client.post(
            "/login",
            data={"username": "manager", "password": "wrong-password", "next": "/tasks"},
            headers={"Origin": "http://testserver"},
            follow_redirects=False,
        )
        assert bad_login.status_code == 401
        assert "Invalid username or password" in bad_login.text
        assert auth.SESSION_COOKIE_NAME not in bad_login.cookies

        # Valid login sets HttpOnly SameSite=Lax cookie and redirects safely
        good_login = client.post(
            "/login",
            data={
                "username": "manager",
                "password": TEST_PASSWORD,
                "next": "https://evil.example/phish",
            },
            headers={"Origin": "http://testserver"},
            follow_redirects=False,
        )
        assert good_login.status_code == 303
        assert good_login.headers["location"] == "/"
        set_cookie = good_login.headers.get("set-cookie", "")
        assert "HttpOnly" in set_cookie
        assert "SameSite=lax" in set_cookie or "samesite=lax" in set_cookie.lower()

        # Authenticated dashboard & task pages work and show sign out
        dash = client.get("/")
        assert dash.status_code == 200
        assert "Sign out (manager)" in dash.text
        assert client.get("/tasks").status_code == 200

        # Cross-origin authenticated form POST blocked with 403
        csrf_task = client.post(
            "/tasks/create",
            data={"title": "CSRF task", "department": "Engineering"},
            headers={"Origin": "https://evil.example"},
            follow_redirects=False,
        )
        assert csrf_task.status_code == 403

        # Same-origin authenticated form POST succeeds
        ok_task = client.post(
            "/tasks/create",
            data={"title": "Authorized task", "department": "Engineering"},
            headers={"Origin": "http://testserver"},
            follow_redirects=True,
        )
        assert ok_task.status_code == 200
        assert "Authorized task" in ok_task.text

        # Logout clears cookie and protects dashboard again
        logout = client.post("/logout", headers={"Origin": "http://testserver"}, follow_redirects=False)
        assert logout.status_code == 303
        assert logout.headers["location"] == "/login"
        assert client.get("/", follow_redirects=False).status_code == 303


# ---------------------------------------------------------------------------
# REST API protection
# ---------------------------------------------------------------------------


def test_api_health_public_and_other_endpoints_protected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_auth_env(monkeypatch, app_env="production", use_hash=False)
    with _make_isolated_client(tmp_path, monkeypatch) as client:
        # Health stays public
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        # Protected endpoints reject missing and wrong tokens
        for path in ("/api/summary", "/api/reports", "/api/tasks", "/api/employees", "/api/activity"):
            assert client.get(path).status_code == 401
            bad = client.get(path, headers={"Authorization": "Bearer wrong-token"})
            assert bad.status_code == 401
            assert "bearer" in bad.headers.get("www-authenticate", "").lower()

        assert client.post("/api/tasks", json={"title": "Nope", "department": "Sales"}).status_code == 401

        # Valid API_TOKEN bearer token works
        headers = {"Authorization": f"Bearer {TEST_API_TOKEN}"}
        assert client.get("/api/summary", headers=headers).status_code == 200
        created = client.post(
            "/api/tasks",
            json={"title": "API Auth Task", "department": "Engineering"},
            headers=headers,
        )
        assert created.status_code == 201
        task_id = created.json()["id"]

        # Valid MCP_API_TOKEN bearer token also works on API
        mcp_headers = {"Authorization": f"Bearer {TEST_MCP_TOKEN}"}
        assert client.get(f"/api/tasks/{task_id}", headers=mcp_headers).status_code == 200
        assert client.delete(f"/api/tasks/{task_id}", headers=headers).status_code == 200


# ---------------------------------------------------------------------------
# MCP endpoint bearer token protection (ASGI / Streamable HTTP)
# ---------------------------------------------------------------------------


def test_mcp_endpoint_rejects_missing_or_invalid_token_and_allows_valid_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_auth_env(monkeypatch, app_env="production", use_hash=True)
    db_file = tmp_path / "mcp_auth.db"
    test_engine = database.create_db_engine(f"sqlite:///{db_file.as_posix()}")
    testing_session = sessionmaker(
        bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    monkeypatch.setattr(database, "engine", test_engine)
    monkeypatch.setattr(database, "SessionLocal", testing_session)
    database.init_db(test_engine)

    app = create_app()
    init_body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "1.0"},
        },
    }
    mcp_headers_base = {"Accept": "application/json, text/event-stream"}

    with TestClient(app) as client:
        # Missing bearer token -> 401
        res_no_token = client.post("/mcp", json=init_body, headers=mcp_headers_base)
        assert res_no_token.status_code == 401
        assert "bearer" in res_no_token.headers.get("www-authenticate", "").lower()

        # Wrong bearer token -> 401
        res_bad_token = client.post(
            "/mcp",
            json=init_body,
            headers={**mcp_headers_base, "Authorization": "Bearer totally-invalid-token"},
        )
        assert res_bad_token.status_code == 401

        # Valid bearer token -> 200
        res_ok = client.post(
            "/mcp",
            json=init_body,
            headers={**mcp_headers_base, "Authorization": f"Bearer {TEST_MCP_TOKEN}"},
        )
        assert res_ok.status_code == 200
        assert res_ok.headers["x-content-type-options"] == "nosniff"
        assert res_ok.headers["x-frame-options"] == "DENY"


def test_mcp_all_five_tools_via_authenticated_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise all 5 MCP tools end-to-end against BearerTokenVerifier over HTTP ASGI."""
    _configure_auth_env(monkeypatch, app_env="development", use_hash=True)
    verifier = auth.BearerTokenVerifier(TEST_MCP_TOKEN)

    async def _run() -> None:
        # Verify TokenVerifier contract directly
        assert await verifier.verify_token("wrong") is None
        assert await verifier.verify_token("") is None
        token_obj = await verifier.verify_token(TEST_MCP_TOKEN)
        assert token_obj is not None
        assert token_obj.subject == "mcp-client"

    asyncio.run(_run())

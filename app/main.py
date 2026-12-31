"""FastAPI entry point for TaskPilot with integrated FastMCP Streamable HTTP."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastmcp.utilities.lifespan import combine_lifespans

from app import __version__, auth, database, services
from app.mcp.server import mcp
from app.routes import api, web

STATIC_DIR = Path(__file__).resolve().parent / "static"
MCP_MOUNT_PATH = os.getenv("MCP_PATH", "/mcp").rstrip("/") or "/mcp"

SECURITY_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"same-origin"),
)


class SecurityHeadersMiddleware:
    """Pure ASGI middleware adding lightweight security headers without buffering SSE."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def _send_with_headers(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existing = {name.lower() for name, _value in headers}
                for name, value in SECURITY_HEADERS:
                    if name not in existing:
                        headers.append((name, value))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, _send_with_headers)


def create_app() -> FastAPI:
    """Build and configure the TaskPilot FastAPI application."""
    auth_settings = auth.validate_auth_settings()
    mcp_auth = auth.build_mcp_auth_provider(auth_settings)
    mcp_path = os.getenv("MCP_PATH", MCP_MOUNT_PATH).rstrip("/") or "/mcp"

    # Create FastMCP Streamable HTTP sub-application serving directly at /mcp
    # (avoids Starlette's 307 redirect when clients POST to /mcp without a trailing slash).
    mcp_app = mcp.http_app(path=mcp_path, transport="streamable-http", auth=mcp_auth)

    @asynccontextmanager
    async def taskpilot_lifespan(_app: FastAPI) -> AsyncIterator[None]:
        """Validate auth config, initialize database schema, and optionally seed demo data."""
        auth.validate_auth_settings()
        database.init_db()
        should_seed = os.getenv("SEED_DEMO_DATA", "true").strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        )
        if should_seed:
            db = database.SessionLocal()
            try:
                services.seed_demo_data(db)
            finally:
                db.close()
        yield

    is_prod = auth_settings.app_env == "production"
    application = FastAPI(
        title="TaskPilot",
        description="Work organized. Teams accountable. Deadlines under control.",
        version=__version__,
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
        lifespan=combine_lifespans(taskpilot_lifespan, mcp_app.lifespan),
    )

    application.add_middleware(SecurityHeadersMiddleware)

    @application.exception_handler(auth.WebAuthRequired)
    async def _handle_web_auth_required(
        _request: Request, exc: auth.WebAuthRequired
    ) -> RedirectResponse:
        return RedirectResponse(url=auth.login_redirect_url(exc.next_url), status_code=303)

    # Static assets
    application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # REST API and server-rendered web UI
    application.include_router(api.router)
    application.include_router(web.auth_router)
    application.include_router(web.router)

    # FastMCP Streamable HTTP endpoint (serves directly at /mcp with no redirect)
    application.mount("/", mcp_app)
    return application


app = create_app()

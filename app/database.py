"""Database configuration and session management for TaskPilot.

Supports SQLite for local development and PostgreSQL (or any SQLAlchemy
supported database) via the DATABASE_URL environment variable.
"""

from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# Load environment variables from .env in project root if present.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

DEFAULT_SQLITE_PATH = PROJECT_ROOT / "taskpilot.db"
DEFAULT_DATABASE_URL = f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"


def get_database_url() -> str:
    """Return the configured database URL, defaulting to local SQLite."""
    raw = os.getenv("DATABASE_URL", "").strip()
    if not raw:
        return DEFAULT_DATABASE_URL
    # Handle legacy postgres:// URLs cleanly for SQLAlchemy 2.x.
    if raw.startswith("postgres://"):
        return raw.replace("postgres://", "postgresql+psycopg://", 1)
    return raw


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine tuned for SQLite or PostgreSQL."""
    is_sqlite = database_url.startswith("sqlite")
    kwargs: dict[str, Any] = {"future": True, "pool_pre_ping": not is_sqlite}

    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_size"] = int(os.getenv("DB_POOL_SIZE", "5"))
        kwargs["max_overflow"] = int(os.getenv("DB_MAX_OVERFLOW", "10"))

    db_engine = create_engine(database_url, **kwargs)

    if is_sqlite:
        @event.listens_for(db_engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return db_engine


class Base(DeclarativeBase):
    """Declarative base for all TaskPilot ORM models."""


DATABASE_URL = get_database_url()
engine = create_db_engine(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(target_engine: Engine | None = None) -> None:
    """Create all database tables if they do not exist yet."""
    # Import models so metadata is registered before create_all.
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=target_engine or engine)

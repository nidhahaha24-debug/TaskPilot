"""Shared pytest fixtures providing an isolated SQLite database per test."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app import database, services
from app.main import app


@pytest.fixture()
def test_db_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[Session, None, None]:
    """Bind TaskPilot's database engine and SessionLocal to a fresh temporary SQLite DB."""
    db_file = tmp_path / "test_taskpilot.db"
    test_url = f"sqlite:///{db_file.as_posix()}"
    test_engine = database.create_db_engine(test_url)
    TestingSessionLocal = sessionmaker(
        bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    monkeypatch.setattr(database, "engine", test_engine)
    monkeypatch.setattr(database, "SessionLocal", TestingSessionLocal)
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_ENABLED", "false")

    database.init_db(test_engine)

    def _override_get_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[database.get_db] = _override_get_db

    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        app.dependency_overrides.clear()
        test_engine.dispose()


@pytest.fixture()
def seeded_db(test_db_session: Session) -> Session:
    """Return a test DB session preloaded with demo employees and tasks."""
    services.seed_demo_data(test_db_session)
    return test_db_session


@pytest.fixture()
def client(test_db_session: Session) -> Generator[TestClient, None, None]:
    """FastAPI TestClient wired to the isolated temporary database."""
    with TestClient(app) as test_client:
        yield test_client

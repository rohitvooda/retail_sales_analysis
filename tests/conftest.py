"""Shared test fixture providing an isolated FastAPI TestClient + temp SQLite DB."""

from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path

# Ensure pytest never binds to a developer's local .env PostgreSQL database during collection
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["ENABLE_SCHEDULER"] = "false"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from src.backend import database, main
from src.backend.config import get_settings


@pytest.fixture()
def api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    db_file = tmp_path / "test_app.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("JWT_SECRET_KEY", "test_only_jwt_secret_key_for_pytest_suite_123456")
    monkeypatch.setenv("PAYMENT_MODE", "test")
    monkeypatch.setenv("ALLOW_LIVE_PAYMENTS", "false")
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    get_settings.cache_clear()

    test_engine = database._make_engine(f"sqlite:///{db_file.as_posix()}")
    TestSession = sessionmaker(bind=test_engine, autocommit=False, autoflush=False, expire_on_commit=False)
    database.init_db(target_engine=test_engine)

    def _override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app = main.create_app()
    app.dependency_overrides[database.get_db] = _override_get_db
    with TestClient(app) as client:
        yield client
    test_engine.dispose()
    get_settings.cache_clear()

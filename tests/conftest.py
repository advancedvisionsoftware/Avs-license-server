"""Pytest configuration for the AVS License Server test suite.

Sets up an SQLite database for testing before any app modules are imported,
then runs Alembic migrations to create the schema.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# ── Set test environment BEFORE any app imports ───────────────
TEST_DB_PATH = Path(__file__).resolve().parent / "test.db"

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH}"
os.environ["APP_DEBUG"] = "false"
os.environ["LOG_LEVEL"] = "WARNING"

# Make project root importable
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Clear cached settings so the test env vars take effect
from app.config.settings import get_settings  # noqa: E402

get_settings.cache_clear()

# ── Import app modules (engine now uses SQLite) ──────────────
from app.database.connection import Base, SessionLocal, engine  # noqa: E402

import app.models  # noqa: E402, F401  – register all models on Base.metadata
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _run_migrations() -> None:
    """Run Alembic migrations against the test SQLite database once per session."""
    # Remove any stale test database
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()

    # Run migration
    alembic_cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    command.upgrade(alembic_cfg, "head")

    yield

    # Dispose engine to release the SQLite file lock on Windows
    engine.dispose()

    # Clean up after the session
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()


@pytest.fixture()
def db_session():
    """Provide a clean database session for each test."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        # Clean all data after each test
        with engine.connect() as conn:
            for table in reversed(Base.metadata.sorted_tables):
                conn.execute(table.delete())
            conn.commit()

"""Pytest configuration for the AVS License Server test suite.

Sets up an SQLite database for testing before any app modules are imported,
then runs Alembic migrations to create the schema.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import sqlalchemy as sa

# ── Set test environment BEFORE any app imports ───────────────
TEST_DB_PATH = Path(__file__).resolve().parent / "test.db"

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH}"
os.environ["APP_DEBUG"] = "false"
os.environ["LOG_LEVEL"] = "WARNING"
# Tests must not depend on external services or throttle behaviour:
# - no email verification gate (accounts start ACTIVE)
# - no SMTP (email sender no-ops without credentials)
os.environ["ADMIN_SESSION_HTTPS_ONLY"] = "false"
os.environ["ALLOW_UNVERIFIED_PURCHASES"] = "true"
os.environ["EMAIL_VERIFICATION_REQUIRED"] = "false"
os.environ["SMTP_USERNAME"] = ""
os.environ["SMTP_PASSWORD"] = ""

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

# Disable the in-memory HTTP rate limiter — every test shares the
# TestClient IP, so registration/login limits trip across the suite.
# (Account lockout via failed_login_attempts is a separate mechanism
# and remains fully tested.)
from app.utils.rate_limit import RateLimiter  # noqa: E402

RateLimiter.check = lambda self, key: None  # noqa: E731

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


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

    # Seed initial product catalog data
    from app.customer.seed import seed_products

    session = SessionLocal()
    try:
        seed_products(session)
    finally:
        session.close()

    yield

    # Dispose engine to release the SQLite file lock on Windows
    engine.dispose()

    # Clean up after the session
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()


@pytest.fixture(autouse=True)
def _cleanup_tables():
    """Clean all table data after every test (autouse)."""
    yield
    with engine.connect() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
        conn.commit()
        # Reseed migration data that tests rely on existing. The migration
        # inserts this once, but truncation removes it between tests.
        conn.execute(
            sa.text(
                """INSERT INTO notifications
                (title, body, kind, target_plan, recurrence_days, action_url, active)
                VALUES (
                    'Upgrade to Professional',
                    'You''re missing important features! Upgrade to AVS AI Shield Professional for real-time AI antivirus, unlimited cleaning, and priority support.',
                    'upgrade_reminder',
                    'FREE',
                    7,
                    'https://www.avsshield.com/pricing',
                    true
                )"""
            )
        )
        conn.commit()


@pytest.fixture()
def db_session():
    """Provide a database session for tests that need direct ORM access."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def api_client(db_session: SessionLocal):
    """Provide a TestClient with get_db overridden to use the test session.

    This ensures that data seeded via ``db_session`` is visible to the API
    and that both the test and the API share the same transaction.
    """
    from app.database.dependencies import get_db
    from app.main import app

    def _override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()

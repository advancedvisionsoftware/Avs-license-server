"""Database health-check utilities for the AVS License Server."""

from __future__ import annotations

from sqlalchemy import text

from app.database.connection import engine


def check_database_connected() -> bool:
    """Return ``True`` if a simple ``SELECT 1`` succeeds."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def get_migration_version() -> str | None:
    """Return the current Alembic revision, or ``None`` if unavailable."""
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT version_num FROM alembic_version"))
            row = result.fetchone()
            return row[0] if row else None
    except Exception:
        return None

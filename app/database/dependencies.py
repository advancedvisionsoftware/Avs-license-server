"""FastAPI dependency for providing a database session per request."""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy.orm import Session

from app.database.connection import SessionLocal


def get_db() -> Generator[Session, None, None]:
    """Yield a database session and ensure it is closed after the request."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()

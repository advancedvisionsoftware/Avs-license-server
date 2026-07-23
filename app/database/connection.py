"""Database engine and session configuration (PostgreSQL via SQLAlchemy)."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config.settings import get_settings

settings = get_settings()

_db_url = make_url(settings.sqlalchemy_url)

# Extract sslmode from the URL query string (if present) and pass it
# via connect_args so psycopg2 receives it reliably.  This supports
# both Render (no sslmode) and Supabase (sslmode=require).
_connect_args: dict = {}
_sslmode = _db_url.query.get("sslmode")
if _sslmode:
    _connect_args["sslmode"] = _sslmode

engine = create_engine(
    _db_url,
    pool_pre_ping=True,
    echo=settings.APP_DEBUG,
    connect_args=_connect_args,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""

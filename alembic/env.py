# Alembic env script for AVS License Server
from __future__ import annotations

import sys
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlalchemy.engine import make_url

# Ensure the project root is on sys.path so `app` is importable
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config.settings import get_settings  # noqa: E402
from app.database.connection import Base  # noqa: E402
import app.models  # noqa: E402, F401  – ensure all models are registered on Base.metadata

config = context.config

# Override sqlalchemy.url with the value from our settings
_settings = get_settings()
config.set_main_option("sqlalchemy.url", _settings.sqlalchemy_url.replace("%", "%%"))

# Extract sslmode for connect_args (Supabase compatibility)
_alembic_url = make_url(_settings.sqlalchemy_url)
_alembic_connect_args: dict = {}
_sslmode = _alembic_url.query.get("sslmode")
if _sslmode:
    _alembic_connect_args["sslmode"] = _sslmode

target_metadata = Base.metadata


def _is_sqlite() -> bool:
    url = config.get_main_option("sqlalchemy.url") or ""
    return url.startswith("sqlite")


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=_is_sqlite(),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=_alembic_connect_args,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=_is_sqlite(),
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

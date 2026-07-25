"""Startup schema validation.

Compares SQLAlchemy model metadata with the live database schema.
If required columns are missing, fails startup with a clear error
instead of allowing runtime HTTP 500 errors.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

logger = logging.getLogger("avs_license_server.schema_check")


def validate_schema(engine: Engine) -> None:
    """Validate that all ORM model tables and columns exist in the database.

    Raises:
        RuntimeError: If any table or column defined in the SQLAlchemy models
                      is missing from the live database schema.
    """
    from app.database.connection import Base

    inspector = inspect(engine)
    db_tables: set[str] = set(inspector.get_table_names())

    errors: list[str] = []

    for table_name, table in Base.metadata.tables.items():
        if table_name not in db_tables:
            errors.append(f"Table '{table_name}' is defined in models but missing from database.")
            continue

        db_columns = {col["name"] for col in inspector.get_columns(table_name)}
        model_columns = set(table.columns.keys())

        missing = model_columns - db_columns
        if missing:
            for col in sorted(missing):
                errors.append(
                    f"Column '{table_name}.{col}' is defined in model but missing from database. "
                    f"Run 'alembic upgrade head' to apply pending migrations."
                )

    if errors:
        msg = "Schema validation failed!\n" + "\n".join(f"  - {e}" for e in errors)
        logger.error(msg)
        raise RuntimeError(msg)

    logger.info("Schema validation passed: all model tables and columns exist in database.")

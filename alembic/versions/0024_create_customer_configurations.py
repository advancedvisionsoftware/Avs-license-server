"""create customer_configurations table

Revision ID: 0024b5c6d7e8
Revises: 0023a4b5c6d7
Create Date: 2025-07-28 17:30:00

Creates the customer_configurations table for centralized configuration.
Stores a versioned JSON blob per customer with a checksum for efficient
change detection by the desktop application.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0024b5c6d7e8"
down_revision: Union[str, None] = "0023a4b5c6d7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "customer_configurations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "customer_id",
            sa.String(36),
            sa.ForeignKey("customer_accounts.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("version", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.Column(
            "config",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column("checksum", sa.String(64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_customer_configurations_customer_id",
        "customer_configurations",
        ["customer_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_customer_configurations_customer_id",
        table_name="customer_configurations",
    )
    op.drop_table("customer_configurations")

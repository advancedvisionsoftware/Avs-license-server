"""create maintenance_schedules table

Revision ID: 0023a4b5c6d7
Revises: 0022c3d4e5f6
Create Date: 2025-07-28 17:00:00

Creates the maintenance_schedules table for the Smart Maintenance Scheduler.
Tasks are stored as a JSON array to allow future task types without schema changes.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0023a4b5c6d7"
down_revision: Union[str, None] = "0022c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "maintenance_schedules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "customer_id",
            sa.String(36),
            sa.ForeignKey("customer_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "device_id",
            sa.String(36),
            sa.ForeignKey("devices.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("frequency", sa.String(20), nullable=False),
        sa.Column("timezone", sa.String(50), nullable=False, server_default=sa.text("'UTC'")),
        sa.Column("schedule_time", sa.String(5), nullable=False, server_default=sa.text("'03:00'")),
        sa.Column("day_of_week", sa.Integer, nullable=True),
        sa.Column("day_of_month", sa.Integer, nullable=True),
        sa.Column("custom_interval_hours", sa.Integer, nullable=True),
        sa.Column(
            "tasks",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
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
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_maintenance_schedules_customer_id", "maintenance_schedules", ["customer_id"])
    op.create_index("ix_maintenance_schedules_device_id", "maintenance_schedules", ["device_id"])
    op.create_index("ix_maintenance_schedules_frequency", "maintenance_schedules", ["frequency"])
    op.create_index("ix_maintenance_schedules_next_run_at", "maintenance_schedules", ["next_run_at"])


def downgrade() -> None:
    op.drop_index("ix_maintenance_schedules_next_run_at", table_name="maintenance_schedules")
    op.drop_index("ix_maintenance_schedules_frequency", table_name="maintenance_schedules")
    op.drop_index("ix_maintenance_schedules_device_id", table_name="maintenance_schedules")
    op.drop_index("ix_maintenance_schedules_customer_id", table_name="maintenance_schedules")
    op.drop_table("maintenance_schedules")

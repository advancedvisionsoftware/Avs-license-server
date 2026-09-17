"""add device_tombstones table for permanent device removal

When an admin hard-removes a device, a tombstone row records the
fingerprint so it cannot silently re-register on the next sync —
making remote sign-out stick. Admins can clear a tombstone to allow
re-registration (e.g. second-hand hardware).

Revision ID: 0033d4e5f6a7
Revises: 0032c3d4e5f6
Create Date: 2026-09-17 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0033d4e5f6a7"
down_revision: Union[str, None] = "0032c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "device_tombstones",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("device_fingerprint", sa.String(255), nullable=False),
        sa.Column("customer_id", sa.String(64), nullable=True),
        sa.Column("reason", sa.String(255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("device_fingerprint", name="uq_device_tombstones_fingerprint"),
    )
    op.create_index(
        "ix_device_tombstones_fingerprint",
        "device_tombstones",
        ["device_fingerprint"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_device_tombstones_fingerprint", table_name="device_tombstones")
    op.drop_table("device_tombstones")

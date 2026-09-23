"""add install tracking columns to devices

Adds ``edition``, ``installed_at``, ``uninstalled_at`` and
``uninstall_token`` so the backend can track whether the app is
currently installed on a device, which edition is installed, and
allow the uninstaller to mark the device uninstalled without an
auth session.

Revision ID: 0036a7b8c9d0
Revises: 0035f6a7b8c9
Create Date: 2026-09-24 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0036a7b8c9d0"
down_revision: Union[str, None] = "0035f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "devices",
        sa.Column(
            "edition",
            sa.String(20),
            nullable=False,
            server_default="FREE",
        ),
    )
    op.add_column(
        "devices",
        sa.Column("installed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "devices",
        sa.Column("uninstalled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "devices",
        sa.Column("uninstall_token", sa.String(64), nullable=True),
    )
    op.create_index(
        "ix_devices_uninstall_token",
        "devices",
        ["uninstall_token"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_devices_uninstall_token", table_name="devices")
    op.drop_column("devices", "uninstall_token")
    op.drop_column("devices", "uninstalled_at")
    op.drop_column("devices", "installed_at")
    op.drop_column("devices", "edition")

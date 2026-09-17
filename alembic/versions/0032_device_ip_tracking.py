"""add IP tracking columns to devices for anti-piracy detection

Adds ``activation_ip`` / ``last_seen_ip`` so the piracy detector can
measure how many distinct networks a license key is used from.

Revision ID: 0032c3d4e5f6
Revises: 0031b2c3d4e5
Create Date: 2026-09-17 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0032c3d4e5f6"
down_revision: Union[str, None] = "0031b2c3d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("devices", sa.Column("activation_ip", sa.String(length=45), nullable=True))
    op.add_column("devices", sa.Column("last_seen_ip", sa.String(length=45), nullable=True))


def downgrade() -> None:
    op.drop_column("devices", "last_seen_ip")
    op.drop_column("devices", "activation_ip")

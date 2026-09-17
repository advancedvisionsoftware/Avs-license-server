"""add TOTP 2FA columns to admin_users and customer_accounts

Adds ``totp_secret`` / ``totp_enabled`` to both account tables so
admins and customers can enrol an authenticator app (RFC 6238).

Revision ID: 0031b2c3d4e5
Revises: 0030a1b2c3d4
Create Date: 2026-09-17 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0031b2c3d4e5"
down_revision: Union[str, None] = "0030a1b2c3d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for table in ("admin_users", "customer_accounts"):
        op.add_column(table, sa.Column("totp_secret", sa.String(length=64), nullable=True))
        op.add_column(
            table,
            sa.Column(
                "totp_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            ),
        )


def downgrade() -> None:
    for table in ("customer_accounts", "admin_users"):
        op.drop_column(table, "totp_enabled")
        op.drop_column(table, "totp_secret")

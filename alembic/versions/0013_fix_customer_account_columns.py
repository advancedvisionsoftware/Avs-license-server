"""add missing email_verified_at and phone_verified_at columns

Revision ID: 0013_fix_customer_account_columns
Revises: 0012_entitlement_licenses
Create Date: 2025-07-26 00:00:00

The customer_accounts table was initially created on production with an
older version of migration 0008 that lacked the email_verified_at and
phone_verified_at columns.  This migration adds them idempotently.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0013_fix_customer_account_columns"
down_revision: Union[str, None] = "0012_entitlement_licenses"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("customer_accounts")}

    if "email_verified_at" not in columns:
        op.add_column(
            "customer_accounts",
            sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
        )
    if "phone_verified_at" not in columns:
        op.add_column(
            "customer_accounts",
            sa.Column("phone_verified_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    op.drop_column("customer_accounts", "phone_verified_at")
    op.drop_column("customer_accounts", "email_verified_at")

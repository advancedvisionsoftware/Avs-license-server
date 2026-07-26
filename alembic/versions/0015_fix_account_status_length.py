"""fix account_status column size from VARCHAR(20) to VARCHAR(30)

Revision ID: 0015c2d3e4f5
Revises: 0014b1c2d3e4
Create Date: 2025-07-26 00:00:00

Production was created with an early version of migration 0008 that
defined account_status as VARCHAR(20). The model and current migration
0008 both specify String(30). The value 'PENDING_EMAIL_VERIFICATION'
is 28 characters and overflows VARCHAR(20), causing:

    psycopg2.errors.StringDataRightTruncation:
    value too long for type character varying(20)

This migration alters the column to VARCHAR(30) to match the model.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0015c2d3e4f5"
down_revision: Union[str, None] = "0014b1c2d3e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("customer_accounts") as batch_op:
        batch_op.alter_column(
            "account_status",
            existing_type=sa.String(20),
            type_=sa.String(30),
            existing_nullable=False,
            existing_server_default=sa.text("'PENDING_EMAIL_VERIFICATION'"),
        )


def downgrade() -> None:
    with op.batch_alter_table("customer_accounts") as batch_op:
        batch_op.alter_column(
            "account_status",
            existing_type=sa.String(30),
            type_=sa.String(20),
            existing_nullable=False,
            existing_server_default=sa.text("'PENDING_EMAIL_VERIFICATION'"),
        )

"""add customer fields to users and create customer_notes table

Revision ID: 0004_customer_management
Revises: 0003_add_user_notes
Create Date: 2025-07-23 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0004_customer_management"
down_revision: Union[str, None] = "0003_add_user_notes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add new customer fields to users table
    op.add_column("users", sa.Column("company", sa.String(200), nullable=True))
    op.add_column("users", sa.Column("phone", sa.String(50), nullable=True))
    op.add_column("users", sa.Column("country", sa.String(100), nullable=True))
    op.add_column("users", sa.Column("address", sa.String(255), nullable=True))
    op.add_column("users", sa.Column("city", sa.String(100), nullable=True))
    op.add_column("users", sa.Column("state", sa.String(100), nullable=True))
    op.add_column("users", sa.Column("postal_code", sa.String(20), nullable=True))
    op.add_column("users", sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'active'")))
    op.create_index("ix_users_status", "users", ["status"])

    # Create customer_notes table
    op.create_table(
        "customer_notes",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("author", sa.String(100), nullable=False, server_default=sa.text("'admin'")),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("customer_notes")
    op.drop_index("ix_users_status", table_name="users")
    op.drop_column("users", "postal_code")
    op.drop_column("users", "state")
    op.drop_column("users", "city")
    op.drop_column("users", "address")
    op.drop_column("users", "country")
    op.drop_column("users", "phone")
    op.drop_column("users", "company")
    op.drop_column("users", "status")

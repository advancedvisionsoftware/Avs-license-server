"""add customer_plans table

Revision ID: 0016d3e4f5a6
Revises: 0015c2d3e4f5
Create Date: 2025-07-26 15:00:00

New table to track customer plan assignments (FREE, PROFESSIONAL).
Separate from entitlements — FREE customers get a plan but no entitlement
or license. PROFESSIONAL customers get a plan + entitlement + license.
"""

from alembic import op
import sqlalchemy as sa


revision = "0016d3e4f5a6"
down_revision = "0015c2d3e4f5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer_plans",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("uuid", sa.String(36), nullable=False),
        sa.Column("customer_id", sa.String(36), nullable=False),
        sa.Column("plan", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="'ACTIVE'"),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("upgrade_reason", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uuid"),
        sa.ForeignKeyConstraint(["customer_id"], ["customer_accounts.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_customer_plans_uuid", "customer_plans", ["uuid"])
    op.create_index("ix_customer_plans_customer_id", "customer_plans", ["customer_id"])
    op.create_index("ix_customer_plans_plan", "customer_plans", ["plan"])
    op.create_index("ix_customer_plans_status", "customer_plans", ["status"])


def downgrade() -> None:
    op.drop_index("ix_customer_plans_status", table_name="customer_plans")
    op.drop_index("ix_customer_plans_plan", table_name="customer_plans")
    op.drop_index("ix_customer_plans_customer_id", table_name="customer_plans")
    op.drop_index("ix_customer_plans_uuid", table_name="customer_plans")
    op.drop_table("customer_plans")

"""rename customer_plans to customer_subscriptions, add expires_at

Revision ID: 0017e8f9a0b1
Revises: 0016d3e4f5a6
Create Date: 2025-07-26 16:30:00

Renames the customer_plans table to customer_subscriptions to reflect
the new architecture where the subscription is the source of truth.
Also adds an expires_at column for subscription expiry tracking.
"""

from alembic import op
import sqlalchemy as sa


revision = "0017e8f9a0b1"
down_revision = "0016d3e4f5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Rename the table
    op.rename_table("customer_plans", "customer_subscriptions")

    # Add expires_at column
    op.add_column(
        "customer_subscriptions",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )

    # Rename indexes
    op.drop_index("ix_customer_plans_uuid", table_name="customer_subscriptions")
    op.create_index("ix_customer_subscriptions_uuid", "customer_subscriptions", ["uuid"])
    op.drop_index("ix_customer_plans_customer_id", table_name="customer_subscriptions")
    op.create_index("ix_customer_subscriptions_customer_id", "customer_subscriptions", ["customer_id"])
    op.drop_index("ix_customer_plans_plan", table_name="customer_subscriptions")
    op.create_index("ix_customer_subscriptions_plan", "customer_subscriptions", ["plan"])
    op.drop_index("ix_customer_plans_status", table_name="customer_subscriptions")
    op.create_index("ix_customer_subscriptions_status", "customer_subscriptions", ["status"])


def downgrade() -> None:
    # Drop expires_at
    op.drop_column("customer_subscriptions", "expires_at")

    # Rename indexes back
    op.drop_index("ix_customer_subscriptions_status", table_name="customer_subscriptions")
    op.create_index("ix_customer_plans_status", "customer_subscriptions", ["status"])
    op.drop_index("ix_customer_subscriptions_plan", table_name="customer_subscriptions")
    op.create_index("ix_customer_plans_plan", "customer_subscriptions", ["plan"])
    op.drop_index("ix_customer_subscriptions_customer_id", table_name="customer_subscriptions")
    op.create_index("ix_customer_plans_customer_id", "customer_subscriptions", ["customer_id"])
    op.drop_index("ix_customer_subscriptions_uuid", table_name="customer_subscriptions")
    op.create_index("ix_customer_plans_uuid", "customer_subscriptions", ["uuid"])

    # Rename table back
    op.rename_table("customer_subscriptions", "customer_plans")

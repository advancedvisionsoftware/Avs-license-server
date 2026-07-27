"""add orders table

Revision ID: 0020a1b2c3d4
Revises: 0019a1b2c3d4
Create Date: 2025-07-28 12:00:00

Adds the orders table for tracking commercial transactions linked to
customers, products, subscriptions, and licenses.
"""

from alembic import op
import sqlalchemy as sa


revision = "0020a1b2c3d4"
down_revision = "0019a1b2c3d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "orders",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("uuid", sa.String(36), nullable=False),
        sa.Column("customer_id", sa.String(36), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("subscription_id", sa.Integer(), nullable=True),
        sa.Column("license_id", sa.Integer(), nullable=True),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False, server_default=sa.text("0")),
        sa.Column("currency", sa.String(3), nullable=False, server_default=sa.text("'USD'")),
        sa.Column("payment_provider", sa.String(20), nullable=False, server_default=sa.text("'MANUAL'")),
        sa.Column("transaction_id", sa.String(255), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'PENDING'")),
        sa.Column("purchase_date", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("renewal_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invoice_number", sa.String(100), nullable=True),
        sa.Column("invoice_url", sa.String(500), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("license_generated", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("subscription_created", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["customer_id"], ["customer_accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subscription_id"], ["customer_subscriptions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["license_id"], ["entitlement_licenses.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uuid"),
    )
    op.create_index("ix_orders_uuid", "orders", ["uuid"])
    op.create_index("ix_orders_customer_id", "orders", ["customer_id"])
    op.create_index("ix_orders_product_id", "orders", ["product_id"])
    op.create_index("ix_orders_subscription_id", "orders", ["subscription_id"])
    op.create_index("ix_orders_license_id", "orders", ["license_id"])
    op.create_index("ix_orders_transaction_id", "orders", ["transaction_id"])
    op.create_index("ix_orders_status", "orders", ["status"])
    op.create_index("ix_orders_invoice_number", "orders", ["invoice_number"])


def downgrade() -> None:
    op.drop_index("ix_orders_invoice_number", table_name="orders")
    op.drop_index("ix_orders_status", table_name="orders")
    op.drop_index("ix_orders_transaction_id", table_name="orders")
    op.drop_index("ix_orders_license_id", table_name="orders")
    op.drop_index("ix_orders_subscription_id", table_name="orders")
    op.drop_index("ix_orders_product_id", table_name="orders")
    op.drop_index("ix_orders_customer_id", table_name="orders")
    op.drop_index("ix_orders_uuid", table_name="orders")
    op.drop_table("orders")

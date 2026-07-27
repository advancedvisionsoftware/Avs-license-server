"""add max_devices to products, partial unique indexes for active subscription/license

Revision ID: 0019a1b2c3d4
Revises: 0018f0a1b2c3
Create Date: 2025-07-27 12:00:00

Adds:
1. max_devices column to products table (default 1)
2. Partial unique index on customer_subscriptions(customer_id) WHERE status='ACTIVE'
3. Partial unique index on entitlement_licenses(customer_id, entitlement_id) WHERE status='ACTIVE'

These constraints prevent race conditions from creating duplicate active
subscriptions or licenses at the database level.
"""

from alembic import op
import sqlalchemy as sa


revision = "0019a1b2c3d4"
down_revision = "0018f0a1b2c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── Add max_devices column to products ────────────────────
    op.add_column(
        "products",
        sa.Column("max_devices", sa.Integer(), nullable=False, server_default=sa.text("1")),
    )

    # ── Partial unique indexes for data integrity ─────────────
    # These prevent race conditions that application-level checks cannot catch.
    op.create_index(
        "uq_active_subscription",
        "customer_subscriptions",
        ["customer_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
        sqlite_where=sa.text("status = 'ACTIVE'"),
    )

    op.create_index(
        "uq_active_license",
        "entitlement_licenses",
        ["customer_id", "entitlement_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
        sqlite_where=sa.text("status = 'ACTIVE'"),
    )


def downgrade() -> None:
    op.drop_index("uq_active_license", table_name="entitlement_licenses")
    op.drop_index("uq_active_subscription", table_name="customer_subscriptions")
    op.drop_column("products", "max_devices")

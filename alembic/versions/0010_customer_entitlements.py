"""create customer_entitlements table

Revision ID: 0010_customer_entitlements
Revises: 0009_product_catalog
Create Date: 2025-07-25 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0010_customer_entitlements"
down_revision: Union[str, None] = "0009_product_catalog"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "customer_entitlements",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("uuid", sa.String(36), nullable=False, unique=True),
        sa.Column("customer_id", sa.String(36), sa.ForeignKey("customer_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("edition", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("source", sa.String(20), nullable=False, server_default=sa.text("'AUTO_FREE'")),
        sa.Column("activation_type", sa.String(20), nullable=False, server_default=sa.text("'LIFETIME'")),
        sa.Column("valid_from", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("auto_renew", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("subscription_id", sa.String(255), nullable=True),
        sa.Column("order_id", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_customer_entitlements_uuid", "customer_entitlements", ["uuid"], unique=True)
    op.create_index("ix_customer_entitlements_customer_id", "customer_entitlements", ["customer_id"])
    op.create_index("ix_customer_entitlements_product_id", "customer_entitlements", ["product_id"])
    op.create_index("ix_customer_entitlements_edition", "customer_entitlements", ["edition"])
    op.create_index("ix_customer_entitlements_status", "customer_entitlements", ["status"])


def downgrade() -> None:
    op.drop_index("ix_customer_entitlements_status", table_name="customer_entitlements")
    op.drop_index("ix_customer_entitlements_edition", table_name="customer_entitlements")
    op.drop_index("ix_customer_entitlements_product_id", table_name="customer_entitlements")
    op.drop_index("ix_customer_entitlements_customer_id", table_name="customer_entitlements")
    op.drop_index("ix_customer_entitlements_uuid", table_name="customer_entitlements")
    op.drop_table("customer_entitlements")

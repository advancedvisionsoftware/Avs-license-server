"""create entitlement_licenses table

Revision ID: 0012_entitlement_licenses
Revises: 0011_product_releases
Create Date: 2025-07-25 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0012_entitlement_licenses"
down_revision: Union[str, None] = "0011_product_releases"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "entitlement_licenses",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("uuid", sa.String(36), nullable=False, unique=True),
        sa.Column("license_key", sa.String(255), nullable=False, unique=True),
        sa.Column("customer_id", sa.String(36), sa.ForeignKey("customer_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("entitlement_id", sa.Integer(), sa.ForeignKey("customer_entitlements.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("edition", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("activation_type", sa.String(20), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("signature", sa.Text(), nullable=False),
        sa.Column("public_metadata", sa.JSON(), nullable=True),
        sa.Column("private_metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_entitlement_licenses_uuid", "entitlement_licenses", ["uuid"], unique=True)
    op.create_index("ix_entitlement_licenses_license_key", "entitlement_licenses", ["license_key"], unique=True)
    op.create_index("ix_entitlement_licenses_customer_id", "entitlement_licenses", ["customer_id"])
    op.create_index("ix_entitlement_licenses_entitlement_id", "entitlement_licenses", ["entitlement_id"])
    op.create_index("ix_entitlement_licenses_product_id", "entitlement_licenses", ["product_id"])
    op.create_index("ix_entitlement_licenses_edition", "entitlement_licenses", ["edition"])
    op.create_index("ix_entitlement_licenses_status", "entitlement_licenses", ["status"])
    op.create_index("ix_entitlement_licenses_expires_at", "entitlement_licenses", ["expires_at"])
    # Composite index for duplicate-prevention check: one ACTIVE license per entitlement
    op.create_index(
        "ix_entitlement_licenses_entitlement_active",
        "entitlement_licenses",
        ["entitlement_id", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_entitlement_licenses_entitlement_active", table_name="entitlement_licenses")
    op.drop_index("ix_entitlement_licenses_expires_at", table_name="entitlement_licenses")
    op.drop_index("ix_entitlement_licenses_status", table_name="entitlement_licenses")
    op.drop_index("ix_entitlement_licenses_edition", table_name="entitlement_licenses")
    op.drop_index("ix_entitlement_licenses_product_id", table_name="entitlement_licenses")
    op.drop_index("ix_entitlement_licenses_entitlement_id", table_name="entitlement_licenses")
    op.drop_index("ix_entitlement_licenses_customer_id", table_name="entitlement_licenses")
    op.drop_index("ix_entitlement_licenses_license_key", table_name="entitlement_licenses")
    op.drop_index("ix_entitlement_licenses_uuid", table_name="entitlement_licenses")
    op.drop_table("entitlement_licenses")

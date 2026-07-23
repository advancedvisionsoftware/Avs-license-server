"""create products table and add product_id to licenses and license_plans

Revision ID: 0005_product_management
Revises: 0004_customer_management
Create Date: 2025-07-23 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0005_product_management"
down_revision: Union[str, None] = "0004_customer_management"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create products table
    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(200), nullable=False, index=True),
        sa.Column("internal_code", sa.String(100), nullable=False, unique=True, index=True),
        sa.Column("display_name", sa.String(200), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("current_version", sa.String(50), nullable=True),
        sa.Column("minimum_version", sa.String(50), nullable=True),
        sa.Column("latest_version", sa.String(50), nullable=True),
        sa.Column("force_upgrade_version", sa.String(50), nullable=True),
        sa.Column("website", sa.String(500), nullable=True),
        sa.Column("support_email", sa.String(255), nullable=True),
        sa.Column("icon", sa.String(255), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'active'"), index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # Add product_id to license_plans using batch mode (SQLite compatibility)
    with op.batch_alter_table("license_plans") as batch_op:
        batch_op.add_column(sa.Column("product_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_license_plans_product_id", "products", ["product_id"], ["id"], ondelete="SET NULL"
        )
    op.create_index("ix_license_plans_product_id", "license_plans", ["product_id"])

    # Add product_id to licenses using batch mode (SQLite compatibility)
    with op.batch_alter_table("licenses") as batch_op:
        batch_op.add_column(sa.Column("product_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_licenses_product_id", "products", ["product_id"], ["id"], ondelete="SET NULL"
        )
    op.create_index("ix_licenses_product_id", "licenses", ["product_id"])


def downgrade() -> None:
    op.drop_index("ix_licenses_product_id", table_name="licenses")
    with op.batch_alter_table("licenses") as batch_op:
        batch_op.drop_constraint("fk_licenses_product_id", type_="foreignkey")
        batch_op.drop_column("product_id")
    op.drop_index("ix_license_plans_product_id", table_name="license_plans")
    with op.batch_alter_table("license_plans") as batch_op:
        batch_op.drop_constraint("fk_license_plans_product_id", type_="foreignkey")
        batch_op.drop_column("product_id")
    op.drop_table("products")

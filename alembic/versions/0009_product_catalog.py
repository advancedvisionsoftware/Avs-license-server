"""extend products table with catalog fields and create product_downloads table

Revision ID: 0009_product_catalog
Revises: 0008_customer_accounts
Create Date: 2025-07-25 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0009_product_catalog"
down_revision: Union[str, None] = "0008_customer_accounts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── Add new columns to products table ───────────────────
    with op.batch_alter_table("products") as batch_op:
        batch_op.add_column(sa.Column("uuid", sa.String(36), nullable=True))
        batch_op.add_column(sa.Column("short_name", sa.String(100), nullable=True))
        batch_op.add_column(sa.Column("category", sa.String(100), nullable=True))
        batch_op.add_column(sa.Column("product_type", sa.String(50), nullable=True))
        batch_op.add_column(sa.Column("edition", sa.String(50), nullable=True))
        batch_op.add_column(sa.Column("platform", sa.String(50), nullable=True))
        batch_op.add_column(sa.Column("download_url", sa.String(500), nullable=True))
        batch_op.add_column(sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")))
        batch_op.add_column(sa.Column("is_free", sa.Boolean(), nullable=False, server_default=sa.text("false")))
        batch_op.add_column(sa.Column("supports_trial", sa.Boolean(), nullable=False, server_default=sa.text("false")))
        batch_op.add_column(sa.Column("supports_subscription", sa.Boolean(), nullable=False, server_default=sa.text("false")))

    # Backfill uuid for existing rows (dialect-agnostic — works on both SQLite and PostgreSQL)
    import uuid as _uuid

    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id FROM products WHERE uuid IS NULL")).fetchall()
    for row in rows:
        conn.execute(
            sa.text("UPDATE products SET uuid = :uuid WHERE id = :id"),
            {"uuid": str(_uuid.uuid4()), "id": row[0]},
        )

    # Now make uuid non-null and unique
    with op.batch_alter_table("products") as batch_op:
        batch_op.alter_column("uuid", existing_type=sa.String(36), nullable=False)
        batch_op.create_unique_constraint("uq_products_uuid", ["uuid"])

    op.create_index("ix_products_category", "products", ["category"])
    op.create_index("ix_products_platform", "products", ["platform"])

    # ── Create product_downloads table ──────────────────────
    op.create_table(
        "product_downloads",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("platform", sa.String(50), nullable=False),
        sa.Column("download_url", sa.String(500), nullable=False),
        sa.Column("file_size", sa.String(50), nullable=True),
        sa.Column("version", sa.String(50), nullable=True),
        sa.Column("checksum", sa.String(255), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_product_downloads_product_id", "product_downloads", ["product_id"])
    op.create_index("ix_product_downloads_platform", "product_downloads", ["platform"])


def downgrade() -> None:
    op.drop_index("ix_product_downloads_platform", table_name="product_downloads")
    op.drop_index("ix_product_downloads_product_id", table_name="product_downloads")
    op.drop_table("product_downloads")

    op.drop_index("ix_products_platform", table_name="products")
    op.drop_index("ix_products_category", table_name="products")

    with op.batch_alter_table("products") as batch_op:
        batch_op.drop_constraint("uq_products_uuid", type_="unique")
        batch_op.drop_column("supports_subscription")
        batch_op.drop_column("supports_trial")
        batch_op.drop_column("is_free")
        batch_op.drop_column("sort_order")
        batch_op.drop_column("download_url")
        batch_op.drop_column("platform")
        batch_op.drop_column("edition")
        batch_op.drop_column("product_type")
        batch_op.drop_column("category")
        batch_op.drop_column("short_name")
        batch_op.drop_column("uuid")

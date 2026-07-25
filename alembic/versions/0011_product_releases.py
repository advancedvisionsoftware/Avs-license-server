"""create product_releases table

Revision ID: 0011_product_releases
Revises: 0010_customer_entitlements
Create Date: 2025-07-25 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0011_product_releases"
down_revision: Union[str, None] = "0010_customer_entitlements"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "product_releases",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("uuid", sa.String(36), nullable=False, unique=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.String(50), nullable=False),
        sa.Column("release_channel", sa.String(20), nullable=False, server_default=sa.text("'STABLE'")),
        sa.Column("platform", sa.String(20), nullable=False, server_default=sa.text("'WINDOWS_X64'")),
        sa.Column("release_notes", sa.Text(), nullable=True),
        sa.Column("download_url", sa.String(1000), nullable=True),
        sa.Column("sha256_checksum", sa.String(64), nullable=True),
        sa.Column("file_size", sa.Integer(), nullable=True),
        sa.Column("minimum_supported_version", sa.String(50), nullable=True),
        sa.Column("force_update", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("published", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_product_releases_uuid", "product_releases", ["uuid"], unique=True)
    op.create_index("ix_product_releases_product_id", "product_releases", ["product_id"])
    op.create_index("ix_product_releases_version", "product_releases", ["version"])
    op.create_index("ix_product_releases_release_channel", "product_releases", ["release_channel"])
    op.create_index("ix_product_releases_platform", "product_releases", ["platform"])
    op.create_index("ix_product_releases_published", "product_releases", ["published"])
    op.create_index("ix_product_releases_published_at", "product_releases", ["published_at"])
    # Composite index for efficient latest-stable-release lookup
    op.create_index(
        "ix_product_releases_product_channel_published",
        "product_releases",
        ["product_id", "release_channel", "published", "published_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_product_releases_product_channel_published", table_name="product_releases")
    op.drop_index("ix_product_releases_published_at", table_name="product_releases")
    op.drop_index("ix_product_releases_published", table_name="product_releases")
    op.drop_index("ix_product_releases_platform", table_name="product_releases")
    op.drop_index("ix_product_releases_release_channel", table_name="product_releases")
    op.drop_index("ix_product_releases_version", table_name="product_releases")
    op.drop_index("ix_product_releases_product_id", table_name="product_releases")
    op.drop_index("ix_product_releases_uuid", table_name="product_releases")
    op.drop_table("product_releases")

"""create releases and release_downloads tables

Revision ID: 0006_release_management
Revises: 0005_product_management
Create Date: 2025-07-23 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0006_release_management"
down_revision: Union[str, None] = "0005_product_management"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "releases",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("product_id", sa.Integer(), nullable=False, index=True),
        sa.Column("version", sa.String(50), nullable=False, index=True),
        sa.Column("build_number", sa.String(50), nullable=True),
        sa.Column("channel", sa.String(20), nullable=False, server_default=sa.text("'stable'"), index=True),
        sa.Column("release_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("minimum_supported_version", sa.String(50), nullable=True),
        sa.Column("force_upgrade", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("critical_update", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("download_url", sa.String(1000), nullable=True),
        sa.Column("sha256_checksum", sa.String(64), nullable=True),
        sa.Column("installer_size", sa.Integer(), nullable=True),
        sa.Column("release_notes", sa.Text(), nullable=True),
        sa.Column("windows_version_support", sa.String(200), nullable=True),
        sa.Column("architecture", sa.String(10), nullable=False, server_default=sa.text("'x64'")),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'draft'"), index=True),
        sa.Column("download_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("unique_download_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("bandwidth_used", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("rollback_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("is_rolled_back", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("storage_backend", sa.String(20), nullable=True),
        sa.Column("storage_path", sa.String(500), nullable=True),
        sa.Column("signature_fingerprint", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    with op.batch_alter_table("releases") as batch_op:
        batch_op.create_foreign_key(
            "fk_releases_product_id", "products", ["product_id"], ["id"], ondelete="CASCADE"
        )

    op.create_index("ix_releases_product_channel", "releases", ["product_id", "channel"])
    op.create_index("ix_releases_product_status", "releases", ["product_id", "status"])

    op.create_table(
        "release_downloads",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("release_id", sa.Integer(), nullable=False, index=True),
        sa.Column("device_fingerprint", sa.String(255), nullable=True, index=True),
        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("user_agent", sa.String(500), nullable=True),
        sa.Column("app_version", sa.String(50), nullable=True),
        sa.Column("windows_version", sa.String(100), nullable=True),
        sa.Column("architecture", sa.String(10), nullable=True),
        sa.Column("download_status", sa.String(20), nullable=False, server_default=sa.text("'completed'")),
        sa.Column("downloaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, index=True),
    )

    with op.batch_alter_table("release_downloads") as batch_op:
        batch_op.create_foreign_key(
            "fk_release_downloads_release_id", "releases", ["release_id"], ["id"], ondelete="CASCADE"
        )


def downgrade() -> None:
    op.drop_table("release_downloads")
    op.drop_index("ix_releases_product_status", table_name="releases")
    op.drop_index("ix_releases_product_channel", table_name="releases")
    op.drop_table("releases")

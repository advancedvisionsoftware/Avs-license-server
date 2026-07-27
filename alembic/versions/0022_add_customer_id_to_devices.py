"""add customer_id to devices, make license_id nullable

Revision ID: 0022c3d4e5f6
Revises: 0021b1c2d3e4
Create Date: 2025-07-28 16:00:00

Adds customer_id column to devices table and makes license_id
nullable so that FREE customers can have device records without
an entitlement license.
"""

from alembic import op
import sqlalchemy as sa


revision = "0022c3d4e5f6"
down_revision = "0021b1c2d3e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Use batch mode for SQLite compatibility (SQLite doesn't support
    # adding columns with FK constraints directly)
    with op.batch_alter_table("devices") as batch_op:
        batch_op.add_column(
            sa.Column(
                "customer_id",
                sa.String(36),
                nullable=True,
            )
        )
        batch_op.alter_column(
            "license_id",
            existing_type=sa.Integer(),
            nullable=True,
        )

    op.create_index(
        "ix_devices_customer_id",
        "devices",
        ["customer_id"],
    )


def downgrade() -> None:
    with op.batch_alter_table("devices") as batch_op:
        batch_op.alter_column(
            "license_id",
            existing_type=sa.Integer(),
            nullable=False,
        )
    op.drop_index("ix_devices_customer_id", table_name="devices")
    op.drop_column("devices", "customer_id")

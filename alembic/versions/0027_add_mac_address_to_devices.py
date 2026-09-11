"""add mac_address column to devices table

Revision ID: 0027a1b2c3d4
Revises: 0026d8e9f0a1
Create Date: 2026-09-11 04:30:00

Adds the mac_address column to the devices table for collecting
user system MAC address during device registration.
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0027a1b2c3d4"
down_revision = "0026d8e9f0a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "devices",
        sa.Column("mac_address", sa.String(17), nullable=True),
    )
    op.create_index(
        "ix_devices_mac_address",
        "devices",
        ["mac_address"],
    )


def downgrade() -> None:
    op.drop_index("ix_devices_mac_address", table_name="devices")
    op.drop_column("devices", "mac_address")

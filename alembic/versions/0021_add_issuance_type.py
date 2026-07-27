"""add issuance_type to entitlement_licenses

Revision ID: 0021b1c2d3e4
Revises: 0020a1b2c3d4
Create Date: 2025-07-28 13:00:00

Adds the issuance_type column to entitlement_licenses to track how
each license was created (AUTOMATIC_PURCHASE, MANUAL_ADMIN, RESELLER,
PROMOTIONAL, TRIAL, SUPPORT, ENTERPRISE).
"""

from alembic import op
import sqlalchemy as sa


revision = "0021b1c2d3e4"
down_revision = "0020a1b2c3d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "entitlement_licenses",
        sa.Column(
            "issuance_type",
            sa.String(30),
            nullable=False,
            server_default="'MANUAL_ADMIN'",
        ),
    )
    op.create_index(
        "ix_entitlement_licenses_issuance_type",
        "entitlement_licenses",
        ["issuance_type"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_entitlement_licenses_issuance_type",
        table_name="entitlement_licenses",
    )
    op.drop_column("entitlement_licenses", "issuance_type")

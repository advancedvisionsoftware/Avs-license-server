"""add seat_count to customer_entitlements

Adds a per-entitlement seat (device) count so a single PROFESSIONAL
purchase can cover multiple PCs — e.g. 1/2/3/5 licenses bought via
Stripe adjustable quantity. The device-limit check reads this value
before falling back to the product-level max_devices.

Revision ID: 0028e5f6a7b8
Revises: 0027a1b2c3d4
Create Date: 2026-09-17 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0028e5f6a7b8"
down_revision: Union[str, None] = "0027a1b2c3d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "customer_entitlements",
        sa.Column(
            "seat_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )


def downgrade() -> None:
    op.drop_column("customer_entitlements", "seat_count")

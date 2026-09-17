"""add payment_status column to customer_subscriptions

Tracks Stripe dunning state ("PAST_DUE") on the active subscription so
the customer portal can warn the user while Stripe retries a failed
renewal charge. NULL means payments are healthy.

Revision ID: 0034e5f6a7b8
Revises: 0033d4e5f6a7
Create Date: 2026-09-18 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0034e5f6a7b8"
down_revision: Union[str, None] = "0033d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "customer_subscriptions",
        sa.Column("payment_status", sa.String(20), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("customer_subscriptions", "payment_status")

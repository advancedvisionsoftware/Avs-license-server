"""orders: unique transaction_id to stop duplicate Stripe event processing

Stripe delivers webhooks at-least-once and can redeliver concurrently.
The check-then-insert dedup in process_purchase/renew_subscription races
without a DB-level constraint — both transactions pass the SELECT and
insert duplicate orders/entitlements. A partial unique index (NULLs
excluded — manual orders have no transaction id) makes the loser fail
with IntegrityError, which the service then treats as a duplicate.

Revision ID: 0041b2c3d4e5
Revises: 0040a1b2c3d4
Create Date: 2026-11-21
"""

from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op


revision: str = "0041b2c3d4e5"
down_revision: Union[str, None] = "0040a1b2c3d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Deduplicate any pre-existing double-processed events before the
    # constraint goes on — keep the earliest row per transaction_id.
    op.execute(sa.text("""
        DELETE FROM orders
        WHERE transaction_id IS NOT NULL
          AND id NOT IN (
              SELECT MIN(id) FROM orders
              WHERE transaction_id IS NOT NULL
              GROUP BY transaction_id
          )
    """))
    op.create_index(
        "uq_orders_transaction_id",
        "orders",
        ["transaction_id"],
        unique=True,
        postgresql_where=sa.text("transaction_id IS NOT NULL"),
        sqlite_where=sa.text("transaction_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_orders_transaction_id", table_name="orders")

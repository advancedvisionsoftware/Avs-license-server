"""add edition column to license_plans

Revision ID: 0002_add_plan_edition
Revises: 0001_initial
Create Date: 2025-07-23 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0002_add_plan_edition"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "license_plans",
        sa.Column("edition", sa.String(50), nullable=True),
    )
    op.create_index("ix_license_plans_edition", "license_plans", ["edition"])


def downgrade() -> None:
    op.drop_index("ix_license_plans_edition", table_name="license_plans")
    op.drop_column("license_plans", "edition")

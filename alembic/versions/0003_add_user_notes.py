"""add notes column to users

Revision ID: 0003_add_user_notes
Revises: 0002_add_plan_edition
Create Date: 2025-07-23 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0003_add_user_notes"
down_revision: Union[str, None] = "0002_add_plan_edition"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("notes", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "notes")

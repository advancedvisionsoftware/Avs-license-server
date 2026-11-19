"""scam_reports table for community Scam Wave Alerts

Revision ID: 0039c4d5e6f7
Revises: 0038a1b2c3d4
Create Date: 2026-11-19 00:00:00

Stores anonymised user scam reports (registrable host only, never the
full URL) that power the /api/scam-waves aggregation endpoint.

RLS enabled with deny-all policies for anon/authenticated, matching the
convention from migrations 0037/0038 (service-role access only).
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0039c4d5e6f7"
down_revision: Union[str, None] = "0038a1b2c3d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "scam_reports",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("verdict", sa.String(16), nullable=False),
        sa.Column("category", sa.String(64), nullable=True),
        sa.Column("note", sa.String(500), nullable=True),
        sa.Column("device_fingerprint", sa.String(128), nullable=True),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "received_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_scam_reports_host", "scam_reports", ["host"])
    op.create_index("ix_scam_reports_received_at", "scam_reports", ["received_at"])
    # RLS is Postgres-only; the test suite runs on SQLite.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE scam_reports ENABLE ROW LEVEL SECURITY")
        op.execute(
            "CREATE POLICY scam_reports_anon_deny ON scam_reports "
            "TO anon USING (false) WITH CHECK (false)"
        )
        op.execute(
            "CREATE POLICY scam_reports_auth_deny ON scam_reports "
            "TO authenticated USING (false) WITH CHECK (false)"
        )


def downgrade() -> None:
    op.drop_table("scam_reports")

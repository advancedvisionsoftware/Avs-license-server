"""scam_reports: composite index for wave/promotion queries

The community-merge and /api/scam-waves aggregations both filter on
(verdict, received_at) — a composite index keeps them cheap as the
table grows. A (device_fingerprint, received_at) index backs the
ingest-time dedup check.

Revision ID: 0040a1b2c3d4
Revises: 0039c4d5e6f7
Create Date: 2026-11-19
"""

from __future__ import annotations

from typing import Union

from alembic import op


revision: str = "0040a1b2c3d4"
down_revision: Union[str, None] = "0039c4d5e6f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_scam_reports_verdict_received",
        "scam_reports",
        ["verdict", "received_at"],
    )
    op.create_index(
        "ix_scam_reports_fingerprint_received",
        "scam_reports",
        ["device_fingerprint", "received_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_scam_reports_fingerprint_received", table_name="scam_reports")
    op.drop_index("ix_scam_reports_verdict_received", table_name="scam_reports")

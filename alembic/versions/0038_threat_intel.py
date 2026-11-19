"""threat-intel pipeline tables for AVS Scam Shield

Revision ID: 0038a1b2c3d4
Revises: 0037b8c9d0e1
Create Date: 2026-11-19 00:00:00

Adds the three tables backing the signed threat-intel bundle pipeline:

  - threat_intel_snapshots  — last-good indicator set per upstream feed
  - threat_intel_bundles    — versioned signed bundle history
  - threat_intel_indicators — AVS-curated manual block entries

RLS is enabled with deny-all policies for anon/authenticated, matching
the convention from migration 0037 (service-role access only).
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0038a1b2c3d4"
down_revision: Union[str, None] = "0037b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = [
    "threat_intel_snapshots",
    "threat_intel_bundles",
    "threat_intel_indicators",
]


def upgrade() -> None:
    op.create_table(
        "threat_intel_snapshots",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("url_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("host_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("payload_gz", sa.LargeBinary(), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("source", name="uq_threat_intel_snapshots_source"),
    )
    op.create_index("ix_threat_intel_snapshots_source", "threat_intel_snapshots", ["source"])

    op.create_table(
        "threat_intel_bundles",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload_gz", sa.LargeBinary(), nullable=False),
        sa.Column("payload_sha256", sa.String(64), nullable=False),
        sa.Column("signature_hex", sa.String(128), nullable=False),
        sa.Column("url_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("host_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source_stats", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("version", name="uq_threat_intel_bundles_version"),
    )
    op.create_index("ix_threat_intel_bundles_version", "threat_intel_bundles", ["version"])

    op.create_table(
        "threat_intel_indicators",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("value", sa.String(2048), nullable=False),
        sa.Column("category", sa.String(32), nullable=False, server_default="manual"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_threat_intel_indicators_kind", "threat_intel_indicators", ["kind"])
    op.create_index("ix_threat_intel_indicators_value", "threat_intel_indicators", ["value"])

    # RLS — PostgreSQL only; SQLite (tests) skips this section.
    if op.get_bind().dialect.name != "postgresql":
        return

    for table in TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(f"""
            CREATE POLICY "deny_all_anon_{table}"
            ON "{table}"
            FOR ALL
            TO anon, authenticated
            USING (false)
            WITH CHECK (false)
        """)
        op.execute(f'REVOKE ALL ON "{table}" FROM anon')
        op.execute(f'REVOKE ALL ON "{table}" FROM authenticated')

    op.execute("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon")
    op.execute("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM authenticated")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for table in TABLES:
            op.execute(f'DROP POLICY IF EXISTS "deny_all_anon_{table}" ON "{table}"')

    op.drop_index("ix_threat_intel_indicators_value", table_name="threat_intel_indicators")
    op.drop_index("ix_threat_intel_indicators_kind", table_name="threat_intel_indicators")
    op.drop_table("threat_intel_indicators")
    op.drop_index("ix_threat_intel_bundles_version", table_name="threat_intel_bundles")
    op.drop_table("threat_intel_bundles")
    op.drop_index("ix_threat_intel_snapshots_source", table_name="threat_intel_snapshots")
    op.drop_table("threat_intel_snapshots")

"""drop legacy tables and recreate devices + audit_logs with correct FKs

Revision ID: 0018f0a1b2c3
Revises: 0017e8f9a0b1
Create Date: 2025-07-26 17:00:00

Drops legacy tables (users, licenses, license_plans, activations, releases,
release_downloads) that have no ORM models in the new subscription architecture.

Also recreates `devices` and `audit_logs` with correct foreign keys to
`entitlement_licenses` instead of the legacy `licenses` table.
"""

from alembic import op
import sqlalchemy as sa


revision = "0018f0a1b2c3"
down_revision = "0017e8f9a0b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── Fix customer_notes FK: users.id → customer_accounts.id ──
    # The original table had an unnamed FK to users.id (Integer).
    # We need to change both the FK target and the column type (Integer → String(36)).
    # Simplest approach: drop and recreate the table.
    op.drop_table("customer_notes")
    op.create_table(
        "customer_notes",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("customer_id", sa.String(36), sa.ForeignKey("customer_accounts.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("author", sa.String(100), nullable=False, server_default=sa.text("'admin'")),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # ── Drop tables with FKs to legacy tables (order matters) ──
    op.drop_table("activations")
    op.drop_table("release_downloads")
    op.drop_table("releases")

    # audit_logs has FKs to legacy licenses, devices, users
    op.drop_table("audit_logs")

    # devices has FK to legacy licenses
    op.drop_table("devices")

    # Now drop the legacy parent tables
    op.drop_table("licenses")
    op.drop_table("license_plans")
    op.drop_table("users")

    # ── Recreate devices with FK to entitlement_licenses ──────
    op.create_table(
        "devices",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("license_id", sa.Integer(), sa.ForeignKey("entitlement_licenses.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("device_fingerprint", sa.String(255), nullable=False, unique=True, index=True),
        sa.Column("device_name", sa.String(255), nullable=True),
        sa.Column("windows_version", sa.String(100), nullable=True),
        sa.Column("app_version", sa.String(50), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(50), nullable=False, server_default=sa.text("'active'"), index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # ── Recreate audit_logs with correct FKs ──────────────────
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, index=True),
        sa.Column("action", sa.String(100), nullable=False, index=True),
        sa.Column("entity_type", sa.String(50), nullable=True, index=True),
        sa.Column("entity_id", sa.String(255), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("performed_by", sa.String(100), nullable=True, index=True),
        sa.Column("license_id", sa.Integer(), sa.ForeignKey("entitlement_licenses.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("device_id", sa.Uuid, sa.ForeignKey("devices.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("metadata", sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql"), nullable=True),
    )


def downgrade() -> None:
    # Not supported — legacy schema is obsolete.
    pass

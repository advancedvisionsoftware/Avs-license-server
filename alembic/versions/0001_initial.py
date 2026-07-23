"""initial schema – users, license_plans, licenses, devices, activations, audit_logs

Revision ID: 0001_initial
Revises:
Create Date: 2025-01-01 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── users ────────────────────────────────────────────────
    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("last_name", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_users_email", "users", ["email"])

    # ── license_plans ────────────────────────────────────────
    op.create_table(
        "license_plans",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(50), nullable=False, unique=True),
        sa.Column("duration_days", sa.Integer, nullable=True),
        sa.Column("max_devices", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_license_plans_name", "license_plans", ["name"])

    # ── licenses ─────────────────────────────────────────────
    op.create_table(
        "licenses",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("license_key", sa.String(255), nullable=False, unique=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_id", sa.Integer, sa.ForeignKey("license_plans.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", sa.String(50), nullable=False),
        sa.Column("activation_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expiry_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("grace_expiry", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_licenses_license_key", "licenses", ["license_key"])
    op.create_index("ix_licenses_user_id", "licenses", ["user_id"])
    op.create_index("ix_licenses_plan_id", "licenses", ["plan_id"])
    op.create_index("ix_licenses_status", "licenses", ["status"])

    # ── devices ──────────────────────────────────────────────
    op.create_table(
        "devices",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("license_id", sa.Uuid, sa.ForeignKey("licenses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("device_fingerprint", sa.String(255), nullable=False, unique=True),
        sa.Column("device_name", sa.String(255), nullable=True),
        sa.Column("windows_version", sa.String(100), nullable=True),
        sa.Column("app_version", sa.String(50), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_devices_device_fingerprint", "devices", ["device_fingerprint"])
    op.create_index("ix_devices_license_id", "devices", ["license_id"])
    op.create_index("ix_devices_status", "devices", ["status"])

    # ── activations ──────────────────────────────────────────
    op.create_table(
        "activations",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("license_id", sa.Uuid, sa.ForeignKey("licenses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("device_id", sa.Uuid, sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_activations_license_id", "activations", ["license_id"])
    op.create_index("ix_activations_device_id", "activations", ["device_id"])
    op.create_index("ix_activations_status", "activations", ["status"])

    # ── audit_logs ───────────────────────────────────────────
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("entity_type", sa.String(50), nullable=True),
        sa.Column("entity_id", sa.String(255), nullable=True),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("performed_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("license_id", sa.Uuid, sa.ForeignKey("licenses.id", ondelete="SET NULL"), nullable=True),
        sa.Column("device_id", sa.Uuid, sa.ForeignKey("devices.id", ondelete="SET NULL"), nullable=True),
        sa.Column(
            "metadata",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=True,
        ),
    )
    op.create_index("ix_audit_logs_timestamp", "audit_logs", ["timestamp"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_entity_type", "audit_logs", ["entity_type"])
    op.create_index("ix_audit_logs_performed_by", "audit_logs", ["performed_by"])
    op.create_index("ix_audit_logs_license_id", "audit_logs", ["license_id"])
    op.create_index("ix_audit_logs_device_id", "audit_logs", ["device_id"])


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("activations")
    op.drop_table("devices")
    op.drop_table("licenses")
    op.drop_table("license_plans")
    op.drop_table("users")

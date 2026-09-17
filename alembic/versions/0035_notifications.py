"""add notifications + device_notification_deliveries tables

Centralized device-notification system: admins create campaigns
(targeted at FREE / PROFESSIONAL / ALL devices), the desktop app
receives them through the sync endpoint and shows tray popups.

Seeds the weekly "Upgrade to Professional" reminder for FREE users
(recurrence_days=7 → one notification per device per week).

Revision ID: 0035f6a7b8c9
Revises: 0034e5f6a7b8
Create Date: 2026-09-18 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0035f6a7b8c9"
down_revision: Union[str, None] = "0034e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(50), nullable=False, server_default="broadcast"),
        sa.Column("target_plan", sa.String(20), nullable=False, server_default="ALL"),
        sa.Column("recurrence_days", sa.Integer(), nullable=True),
        sa.Column("action_url", sa.String(500), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "device_notification_deliveries",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True),
        sa.Column(
            "notification_id",
            sa.Integer(),
            sa.ForeignKey("notifications.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "device_id",
            sa.Uuid(),
            sa.ForeignKey("devices.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("delivered_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("acked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("action", sa.String(20), nullable=True),
    )
    op.create_index(
        "ix_device_notification_deliveries_notification_id",
        "device_notification_deliveries",
        ["notification_id"],
    )
    op.create_index(
        "ix_device_notification_deliveries_device_id",
        "device_notification_deliveries",
        ["device_id"],
    )

    # Seed the weekly upgrade reminder for FREE users — one tray popup
    # per device per week (4 per month) until they upgrade or an admin
    # disables the campaign.
    op.execute(
        """
        INSERT INTO notifications (title, body, kind, target_plan, recurrence_days, action_url, active)
        VALUES (
            'Upgrade to Professional',
            'You''re missing important features! Upgrade to AVS AI Shield Professional for real-time AI antivirus, unlimited cleaning, and priority support.',
            'upgrade_reminder',
            'FREE',
            7,
            'https://www.avsshield.com/pricing',
            true
        )
        """
    )


def downgrade() -> None:
    op.drop_index("ix_device_notification_deliveries_device_id", table_name="device_notification_deliveries")
    op.drop_index("ix_device_notification_deliveries_notification_id", table_name="device_notification_deliveries")
    op.drop_table("device_notification_deliveries")
    op.drop_table("notifications")

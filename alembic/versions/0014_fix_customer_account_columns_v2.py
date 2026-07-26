"""add remaining missing customer_accounts columns

Revision ID: 0014b1c2d3e4
Revises: 0013a1b2c3d4
Create Date: 2025-07-26 00:00:00

Migration 0013 was applied to production with an earlier version of its
upgrade() function that only added email_verified_at and phone_verified_at.
The migration was later updated to add all 23 missing columns, but Alembic
already recorded revision 0013a1b2c3d4 as applied and will not re-run it.

This migration adds the remaining 21 columns that 0013 was supposed to add
but did not on the production database.  Each column is checked idempotently.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0014b1c2d3e4"
down_revision: Union[str, None] = "0013a1b2c3d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = {col["name"] for col in inspector.get_columns("customer_accounts")}

    # All columns from the CustomerAccount model that 0013 was supposed to add
    # but may not have been added on production.  Each is checked idempotently.
    _COLUMNS = [
        ("deleted_at", sa.DateTime(timezone=True), True, None),
        ("country", sa.String(2), True, None),
        ("timezone", sa.String(50), True, None),
        ("preferred_language", sa.String(10), True, None),
        ("marketing_email_consent", sa.Boolean, False, sa.text("false")),
        ("marketing_sms_consent", sa.Boolean, False, sa.text("false")),
        ("theme_preference", sa.String(20), True, sa.text("'system'")),
        ("notification_preferences", sa.JSON, True, None),
        ("phone_verify_token", sa.String(255), True, None),
        ("phone_verify_expires", sa.DateTime(timezone=True), True, None),
        ("password_reset_token", sa.String(255), True, None),
        ("password_reset_expires", sa.DateTime(timezone=True), True, None),
        ("failed_login_attempts", sa.Integer, False, sa.text("0")),
        ("last_failed_login", sa.DateTime(timezone=True), True, None),
        ("account_locked_until", sa.DateTime(timezone=True), True, None),
        ("last_password_change", sa.DateTime(timezone=True), True, None),
        ("last_login_ip", sa.String(45), True, None),
        ("last_login_user_agent", sa.String(255), True, None),
        ("registration_ip", sa.String(45), True, None),
        ("registration_user_agent", sa.String(255), True, None),
        ("last_login", sa.DateTime(timezone=True), True, None),
    ]

    for name, col_type, nullable, server_default in _COLUMNS:
        if name not in existing:
            op.add_column(
                "customer_accounts",
                sa.Column(name, col_type, nullable=nullable, server_default=server_default),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = {col["name"] for col in inspector.get_columns("customer_accounts")}

    _DROPPABLE = [
        "last_login",
        "registration_user_agent",
        "registration_ip",
        "last_login_user_agent",
        "last_login_ip",
        "last_password_change",
        "account_locked_until",
        "last_failed_login",
        "failed_login_attempts",
        "password_reset_expires",
        "password_reset_token",
        "phone_verify_expires",
        "phone_verify_token",
        "notification_preferences",
        "theme_preference",
        "marketing_sms_consent",
        "marketing_email_consent",
        "preferred_language",
        "timezone",
        "country",
        "deleted_at",
    ]

    for name in _DROPPABLE:
        if name in existing:
            op.drop_column("customer_accounts", name)

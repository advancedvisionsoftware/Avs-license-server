"""fix missing customer_accounts columns from early migration 0008

Revision ID: 0013a1b2c3d4
Revises: 0012_entitlement_licenses
Create Date: 2025-07-26 00:00:00

The customer_accounts table was created on production with an early
version of migration 0008 that was missing many columns.  Since Alembic
already recorded 0008 as applied, those columns were never added.
This migration adds every potentially-missing column idempotently.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0013a1b2c3d4"
down_revision: Union[str, None] = "0012_entitlement_licenses"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = {col["name"] for col in inspector.get_columns("customer_accounts")}

    # Every column from the CustomerAccount model, in migration 0008 order.
    # Only add columns that are missing from the live database.
    _COLUMNS = [
        ("email_verified_at", sa.DateTime(timezone=True), True, None),
        ("phone_verified_at", sa.DateTime(timezone=True), True, None),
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
        "phone_verified_at",
        "email_verified_at",
    ]

    for name in _DROPPABLE:
        if name in existing:
            op.drop_column("customer_accounts", name)

"""create customer_accounts table

Revision ID: 0008_customer_accounts
Revises: 0007_settings
Create Date: 2025-07-25 00:00:00

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0008_customer_accounts"
down_revision: Union[str, None] = "0007_settings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "customer_accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("phone_number", sa.String(20), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("last_name", sa.String(100), nullable=False),
        sa.Column("display_name", sa.String(100), nullable=True),
        # Verification (booleans + timestamps)
        sa.Column("email_verified", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("phone_verified", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("phone_verified_at", sa.DateTime(timezone=True), nullable=True),
        # Status & role & soft delete
        sa.Column("account_status", sa.String(30), nullable=False, server_default=sa.text("'PENDING_EMAIL_VERIFICATION'")),
        sa.Column("role", sa.String(20), nullable=False, server_default=sa.text("'CUSTOMER'")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        # Profile / localization / compliance
        sa.Column("country", sa.String(2), nullable=True),
        sa.Column("timezone", sa.String(50), nullable=True),
        sa.Column("preferred_language", sa.String(10), nullable=True),
        sa.Column("marketing_email_consent", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("marketing_sms_consent", sa.Boolean, nullable=False, server_default=sa.text("false")),
        # Preferences
        sa.Column("theme_preference", sa.String(20), nullable=True, server_default=sa.text("'system'")),
        sa.Column("notification_preferences", sa.JSON, nullable=True),
        # Email verification tokens
        sa.Column("email_verify_token", sa.String(255), nullable=True),
        sa.Column("email_verify_expires", sa.DateTime(timezone=True), nullable=True),
        # Phone verification tokens
        sa.Column("phone_verify_token", sa.String(255), nullable=True),
        sa.Column("phone_verify_expires", sa.DateTime(timezone=True), nullable=True),
        # Password reset
        sa.Column("password_reset_token", sa.String(255), nullable=True),
        sa.Column("password_reset_expires", sa.DateTime(timezone=True), nullable=True),
        # Login security
        sa.Column("failed_login_attempts", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("last_failed_login", sa.DateTime(timezone=True), nullable=True),
        sa.Column("account_locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_password_change", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_login_ip", sa.String(45), nullable=True),
        sa.Column("last_login_user_agent", sa.String(255), nullable=True),
        # Audit
        sa.Column("registration_ip", sa.String(45), nullable=True),
        sa.Column("registration_user_agent", sa.String(255), nullable=True),
        # Timestamps
        sa.Column("last_login", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_customer_accounts_email", "customer_accounts", ["email"])
    op.create_index("ix_customer_accounts_phone_number", "customer_accounts", ["phone_number"])
    op.create_index("ix_customer_accounts_account_status", "customer_accounts", ["account_status"])


def downgrade() -> None:
    op.drop_index("ix_customer_accounts_account_status", table_name="customer_accounts")
    op.drop_index("ix_customer_accounts_phone_number", table_name="customer_accounts")
    op.drop_index("ix_customer_accounts_email", table_name="customer_accounts")
    op.drop_table("customer_accounts")

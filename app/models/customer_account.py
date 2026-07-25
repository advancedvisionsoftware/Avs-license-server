"""Customer Account model for the AVS Shield platform.

This is a completely separate entity from the existing ``User`` model.
The ``User`` model represents license owners managed via the Admin Portal.
The ``CustomerAccount`` model represents self-registered customers who
authenticate via the Customer Portal or desktop application.

The two systems are intentionally isolated:
- Admins use session-based auth with env-configured credentials.
- Customers use JWT-based auth with bcrypt-hashed passwords.

Future-ready fields (display_name, country, timezone, preferred_language,
marketing consents) are included now to avoid costly migrations after
the platform goes live with real customer data.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class CustomerAccount(Base):
    """A self-registered customer who can authenticate and manage licenses.

    Fields:
        id: UUID primary key (generated client-side via Python uuid4).
        email: Unique email address used for login.
        phone_number: Unique phone number in E.164 format (e.g. +1234567890).
        password_hash: bcrypt-hashed password (never plain text).
        first_name: Customer first name.
        last_name: Customer last name.
        display_name: Optional display name for UI personalization.
        email_verified: Whether the customer has verified their email.
        phone_verified: Whether the customer has verified their phone.
        account_status: One of 'active', 'locked', 'disabled'.
        role: Always 'CUSTOMER' for customer accounts.
        country: ISO 3166-1 alpha-2 country code (e.g. 'US', 'GB', 'IN').
        timezone: IANA timezone identifier (e.g. 'America/New_York').
        preferred_language: BCP 47 language tag (e.g. 'en', 'es', 'fr').
        marketing_email_consent: Whether customer opted into marketing emails.
        marketing_sms_consent: Whether customer opted into marketing SMS.
        email_verify_token: Secure token for email verification (nullable).
        email_verify_expires: Expiry datetime for the verification token.
        phone_verify_token: Secure token for phone/SMS verification (nullable).
        phone_verify_expires: Expiry datetime for the phone verification token.
        password_reset_token: Secure token for password reset (nullable).
        password_reset_expires: Expiry datetime for the reset token.
        failed_login_attempts: Counter for rate-limiting.
        locked_until: Datetime until which login is blocked.
        last_login: Datetime of the last successful login.
        created_at: Record creation timestamp.
        updated_at: Record update timestamp.
    """

    __tablename__ = "customer_accounts"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    email: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )
    phone_number: Mapped[str] = mapped_column(
        String(20), unique=True, nullable=False, index=True
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # ── Verification ─────────────────────────────────────────
    email_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    phone_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    # ── Status & Role ────────────────────────────────────────
    account_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", server_default=text("'active'"), index=True
    )
    role: Mapped[str] = mapped_column(
        String(20), nullable=False, default="CUSTOMER", server_default=text("'CUSTOMER'")
    )

    # ── Profile / Localization / Compliance ──────────────────
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    timezone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    preferred_language: Mapped[str | None] = mapped_column(String(10), nullable=True)
    marketing_email_consent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    marketing_sms_consent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    # ── Email verification ───────────────────────────────────
    email_verify_token: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email_verify_expires: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Phone verification (future SMS/OTP) ──────────────────
    phone_verify_token: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone_verify_expires: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Password reset ───────────────────────────────────────
    password_reset_token: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_reset_expires: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Rate limiting / lockout ──────────────────────────────
    failed_login_attempts: Mapped[int] = mapped_column(
        nullable=False, default=0, server_default=text("0")
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Timestamps ───────────────────────────────────────────
    last_login: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

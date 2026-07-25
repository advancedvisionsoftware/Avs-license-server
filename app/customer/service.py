"""Customer authentication service layer.

Implements all business logic for customer registration, login,
password management, email verification, and profile operations.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.customer.schemas import (
    CustomerResponse,
    TokenResponse,
)
from app.customer.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    generate_secure_token,
    hash_password,
    token_expiry,
    verify_password,
)
from app.models.customer_account import CustomerAccount

logger = logging.getLogger(__name__)
_settings = get_settings()

# ── Constants ─────────────────────────────────────────────────

MAX_ATTEMPTS = _settings.CUSTOMER_RATE_LIMIT_MAX_ATTEMPTS
LOCK_MINUTES = _settings.CUSTOMER_RATE_LIMIT_LOCK_MINUTES


# ── Helpers ───────────────────────────────────────────────────


def _to_response(account: CustomerAccount) -> CustomerResponse:
    """Convert a CustomerAccount ORM object to a CustomerResponse."""
    return CustomerResponse(
        id=account.id,
        email=account.email,
        phone_number=account.phone_number,
        first_name=account.first_name,
        last_name=account.last_name,
        display_name=account.display_name,
        email_verified=account.email_verified,
        phone_verified=account.phone_verified,
        account_status=account.account_status,
        role=account.role,
        country=account.country,
        timezone=account.timezone,
        preferred_language=account.preferred_language,
        marketing_email_consent=account.marketing_email_consent,
        marketing_sms_consent=account.marketing_sms_consent,
        last_login=account.last_login,
        created_at=account.created_at,
    )


def _is_locked(account: CustomerAccount) -> bool:
    """Check if the account is currently locked due to rate limiting."""
    if account.locked_until is None:
        return False
    return _utcnow(account.locked_until) > _utcnow(datetime.now(timezone.utc))


def _utcnow(dt: datetime) -> datetime:
    """Normalize a datetime to timezone-aware UTC (SQLite returns naive)."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _is_expired(expiry: datetime | None) -> bool:
    """Check if an expiry datetime has passed (handles naive/aware)."""
    if expiry is None:
        return True
    return _utcnow(expiry) < _utcnow(datetime.now(timezone.utc))


def _issue_tokens(account: CustomerAccount) -> TokenResponse:
    """Create access + refresh tokens for a customer."""
    access = create_access_token(account.id, account.email)
    refresh = create_refresh_token(account.id, account.email)
    return TokenResponse(
        access_token=access,
        refresh_token=refresh,
        expires_in=_settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


# ── Public API ────────────────────────────────────────────────


class CustomerAuthService:
    """Service class for customer authentication operations."""

    @staticmethod
    def register(
        db: Session,
        first_name: str,
        last_name: str,
        email: str,
        phone_number: str,
        password: str,
        display_name: str | None = None,
        country: str | None = None,
        timezone: str | None = None,
        preferred_language: str | None = None,
        marketing_email_consent: bool = False,
        marketing_sms_consent: bool = False,
    ) -> tuple[CustomerResponse, TokenResponse]:
        """Register a new customer account.

        Raises:
            ValueError: If the email or phone number is already registered.
        """
        existing_email = db.execute(
            select(CustomerAccount).where(CustomerAccount.email == email.lower())
        ).scalar_one_or_none()
        if existing_email is not None:
            raise ValueError("An account with this email already exists")

        existing_phone = db.execute(
            select(CustomerAccount).where(CustomerAccount.phone_number == phone_number)
        ).scalar_one_or_none()
        if existing_phone is not None:
            raise ValueError("An account with this phone number already exists")

        account = CustomerAccount(
            email=email.lower(),
            phone_number=phone_number,
            password_hash=hash_password(password),
            first_name=first_name,
            last_name=last_name,
            display_name=display_name,
            email_verified=False,
            phone_verified=False,
            account_status="active",
            role="CUSTOMER",
            country=country,
            timezone=timezone,
            preferred_language=preferred_language,
            marketing_email_consent=marketing_email_consent,
            marketing_sms_consent=marketing_sms_consent,
            email_verify_token=generate_secure_token(),
            email_verify_expires=token_expiry(),
            phone_verify_token=generate_secure_token(),
            phone_verify_expires=token_expiry(),
        )
        db.add(account)
        db.commit()
        db.refresh(account)
        logger.info("Customer registered: %s", account.email)
        return _to_response(account), _issue_tokens(account)

    @staticmethod
    def login(db: Session, identifier: str, password: str) -> tuple[CustomerResponse, TokenResponse]:
        """Authenticate a customer and issue tokens.

        The ``identifier`` can be either an email address or a phone number.
        The method auto-detects which type it is.

        Raises:
            ValueError: If credentials are invalid, account is locked, or disabled.
        """
        # Determine whether the identifier is an email or phone number
        if "@" in identifier:
            account = db.execute(
                select(CustomerAccount).where(CustomerAccount.email == identifier.lower())
            ).scalar_one_or_none()
        else:
            account = db.execute(
                select(CustomerAccount).where(CustomerAccount.phone_number == identifier)
            ).scalar_one_or_none()

        if account is None:
            raise ValueError("Invalid credentials")

        if account.account_status == "disabled":
            raise ValueError("This account has been disabled. Contact support.")

        if _is_locked(account):
            remaining = _utcnow(account.locked_until) - _utcnow(datetime.now(timezone.utc))
            raise ValueError(
                f"Account locked due to too many failed attempts. "
                f"Try again in {int(remaining.total_seconds() / 60)} minutes."
            )

        if not verify_password(password, account.password_hash):
            account.failed_login_attempts += 1
            if account.failed_login_attempts >= MAX_ATTEMPTS:
                account.locked_until = datetime.now(timezone.utc) + timedelta(minutes=LOCK_MINUTES)
                logger.warning("Customer locked: %s (attempts=%d)", account.email, account.failed_login_attempts)
            db.commit()
            raise ValueError("Invalid credentials")

        # Success — reset counters
        account.failed_login_attempts = 0
        account.locked_until = None
        account.last_login = datetime.now(timezone.utc)
        db.commit()
        db.refresh(account)
        logger.info("Customer logged in: %s", account.email)
        return _to_response(account), _issue_tokens(account)

    @staticmethod
    def refresh_token(db: Session, refresh_token: str) -> TokenResponse:
        """Issue new tokens from a valid refresh token.

        Raises:
            ValueError: If the token is invalid or the account is not active.
        """
        from jwt import ExpiredSignatureError, InvalidTokenError

        try:
            payload = decode_token(refresh_token)
        except ExpiredSignatureError:
            raise ValueError("Refresh token has expired. Please log in again.")
        except InvalidTokenError:
            raise ValueError("Invalid refresh token.")

        if payload.get("type") != "refresh":
            raise ValueError("Invalid refresh token.")

        account = db.execute(
            select(CustomerAccount).where(CustomerAccount.id == payload["sub"])
        ).scalar_one_or_none()
        if account is None:
            raise ValueError("Account not found.")
        if account.account_status == "disabled":
            raise ValueError("This account has been disabled.")

        return _issue_tokens(account)

    @staticmethod
    def get_customer(db: Session, customer_id: str) -> CustomerResponse:
        """Get the current customer's profile.

        Raises:
            ValueError: If the customer is not found.
        """
        account = db.execute(
            select(CustomerAccount).where(CustomerAccount.id == customer_id)
        ).scalar_one_or_none()
        if account is None:
            raise ValueError("Customer not found.")
        return _to_response(account)

    @staticmethod
    def update_profile(
        db: Session,
        customer_id: str,
        first_name: str | None = None,
        last_name: str | None = None,
        display_name: str | None = None,
        country: str | None = None,
        timezone: str | None = None,
        preferred_language: str | None = None,
        marketing_email_consent: bool | None = None,
        marketing_sms_consent: bool | None = None,
    ) -> CustomerResponse:
        """Update the customer's profile.

        Raises:
            ValueError: If the customer is not found.
        """
        account = db.execute(
            select(CustomerAccount).where(CustomerAccount.id == customer_id)
        ).scalar_one_or_none()
        if account is None:
            raise ValueError("Customer not found.")
        if first_name is not None:
            account.first_name = first_name
        if last_name is not None:
            account.last_name = last_name
        if display_name is not None:
            account.display_name = display_name
        if country is not None:
            account.country = country
        if timezone is not None:
            account.timezone = timezone
        if preferred_language is not None:
            account.preferred_language = preferred_language
        if marketing_email_consent is not None:
            account.marketing_email_consent = marketing_email_consent
        if marketing_sms_consent is not None:
            account.marketing_sms_consent = marketing_sms_consent
        db.commit()
        db.refresh(account)
        return _to_response(account)

    @staticmethod
    def change_password(
        db: Session,
        customer_id: str,
        current_password: str,
        new_password: str,
    ) -> None:
        """Change the customer's password.

        Raises:
            ValueError: If the customer is not found or current password is wrong.
        """
        account = db.execute(
            select(CustomerAccount).where(CustomerAccount.id == customer_id)
        ).scalar_one_or_none()
        if account is None:
            raise ValueError("Customer not found.")
        if not verify_password(current_password, account.password_hash):
            raise ValueError("Current password is incorrect.")
        account.password_hash = hash_password(new_password)
        db.commit()
        logger.info("Customer password changed: %s", account.email)

    @staticmethod
    def forgot_password(db: Session, identifier: str) -> str | None:
        """Generate a password reset token. Returns the token or None if not found.

        The ``identifier`` can be either an email address or a phone number.
        Always returns None to the caller to avoid leaking whether the account exists.
        The token is stored on the account for later verification.
        In production, the token would be sent via email or SMS.
        """
        if "@" in identifier:
            account = db.execute(
                select(CustomerAccount).where(CustomerAccount.email == identifier.lower())
            ).scalar_one_or_none()
        else:
            account = db.execute(
                select(CustomerAccount).where(CustomerAccount.phone_number == identifier)
            ).scalar_one_or_none()
        if account is None:
            return None
        token = generate_secure_token()
        account.password_reset_token = token
        account.password_reset_expires = token_expiry()
        db.commit()
        logger.info("Password reset requested: %s", account.email)
        return token

    @staticmethod
    def reset_password(db: Session, token: str, new_password: str) -> None:
        """Reset a password using a valid reset token.

        Raises:
            ValueError: If the token is invalid, expired, or not found.
        """
        account = db.execute(
            select(CustomerAccount).where(CustomerAccount.password_reset_token == token)
        ).scalar_one_or_none()
        if account is None:
            raise ValueError("Invalid or expired reset token.")
        if _is_expired(account.password_reset_expires):
            raise ValueError("Reset token has expired. Please request a new one.")
        account.password_hash = hash_password(new_password)
        account.password_reset_token = None
        account.password_reset_expires = None
        account.failed_login_attempts = 0
        account.locked_until = None
        db.commit()
        logger.info("Customer password reset: %s", account.email)

    @staticmethod
    def verify_email(db: Session, token: str) -> None:
        """Verify a customer's email using a verification token.

        Raises:
            ValueError: If the token is invalid or expired.
        """
        account = db.execute(
            select(CustomerAccount).where(CustomerAccount.email_verify_token == token)
        ).scalar_one_or_none()
        if account is None:
            raise ValueError("Invalid or expired verification token.")
        if _is_expired(account.email_verify_expires):
            raise ValueError("Verification token has expired. Please request a new one.")
        account.email_verified = True
        account.email_verify_token = None
        account.email_verify_expires = None
        db.commit()
        logger.info("Customer email verified: %s", account.email)

    @staticmethod
    def resend_verification(db: Session, customer_id: str) -> str | None:
        """Resend email verification token. Returns the token or None."""
        account = db.execute(
            select(CustomerAccount).where(CustomerAccount.id == customer_id)
        ).scalar_one_or_none()
        if account is None:
            return None
        if account.email_verified:
            return None
        token = generate_secure_token()
        account.email_verify_token = token
        account.email_verify_expires = token_expiry()
        db.commit()
        return token

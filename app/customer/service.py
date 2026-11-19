"""Customer authentication service layer.

Implements all business logic for customer registration, login,
password management, email verification, and profile operations.
"""

from __future__ import annotations

import logging
import re
import threading
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.customer.email_service import send_account_created, send_email_verification, send_password_reset
from app.customer.schemas import (
    CustomerResponse,
    TokenResponse,
)
from app.customer.security import (
    create_access_token,
    create_pre_2fa_token,
    create_refresh_token,
    decode_token,
    generate_secure_token,
    hash_password,
    token_expiry,
    verify_password,
)
from app.utils.totp import generate_secret, provisioning_uri, verify_totp
from app.models.customer_account import AccountStatus, CustomerAccount
from app.models.customer_subscription import CustomerSubscription, SubscriptionStatus, SubscriptionPlan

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
        email_verified_at=account.email_verified_at,
        phone_verified_at=account.phone_verified_at,
        account_status=account.account_status,
        role=account.role,
        country=account.country,
        timezone=account.timezone,
        preferred_language=account.preferred_language,
        marketing_email_consent=account.marketing_email_consent,
        marketing_sms_consent=account.marketing_sms_consent,
        theme_preference=account.theme_preference,
        notification_preferences=account.notification_preferences,
        last_login=account.last_login,
        last_login_ip=account.last_login_ip,
        last_password_change=account.last_password_change,
        totp_enabled=account.totp_enabled,
        created_at=account.created_at,
    )


def _is_locked(account: CustomerAccount) -> bool:
    """Check if the account is currently locked due to rate limiting."""
    if account.account_locked_until is None:
        return False
    return _utcnow(account.account_locked_until) > _utcnow(datetime.now(dt_timezone.utc))


def _utcnow(dt: datetime) -> datetime:
    """Normalize a datetime to timezone-aware UTC (SQLite returns naive)."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=dt_timezone.utc)
    return dt


def _is_expired(expiry: datetime | None) -> bool:
    """Check if an expiry datetime has passed (handles naive/aware)."""
    if expiry is None:
        return True
    return _utcnow(expiry) < _utcnow(datetime.now(dt_timezone.utc))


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
        registration_ip: str | None = None,
        registration_user_agent: str | None = None,
    ) -> tuple[CustomerResponse, TokenResponse]:
        """Register a new customer account.

        Raises:
            ValueError: If the email or phone number is already registered.
        """
        email = email.strip().lower()
        existing_email = db.execute(
            select(CustomerAccount).where(CustomerAccount.email == email)
        ).scalar_one_or_none()
        if existing_email is not None:
            raise ValueError("An account with this email already exists")

        existing_phone = db.execute(
            select(CustomerAccount).where(CustomerAccount.phone_number == phone_number)
        ).scalar_one_or_none()
        if existing_phone is not None:
            raise ValueError("An account with this phone number already exists")

        now = datetime.now(dt_timezone.utc)

        # Determine initial account status based on email verification setting
        if _settings.EMAIL_VERIFICATION_REQUIRED:
            initial_status = AccountStatus.PENDING_EMAIL_VERIFICATION.value
            email_verified = False
        else:
            initial_status = AccountStatus.ACTIVE.value
            email_verified = True

        account = CustomerAccount(
            email=email,
            phone_number=phone_number,
            password_hash=hash_password(password),
            first_name=first_name,
            last_name=last_name,
            display_name=display_name,
            email_verified=email_verified,
            phone_verified=False,
            account_status=initial_status,
            role="CUSTOMER",
            country=country,
            timezone=timezone,
            preferred_language=preferred_language,
            marketing_email_consent=marketing_email_consent,
            marketing_sms_consent=marketing_sms_consent,
            theme_preference="system",
            registration_ip=registration_ip,
            registration_user_agent=registration_user_agent,
            last_password_change=now,
            email_verify_token=generate_secure_token() if _settings.EMAIL_VERIFICATION_REQUIRED else None,
            email_verify_expires=token_expiry() if _settings.EMAIL_VERIFICATION_REQUIRED else None,
            phone_verify_token=generate_secure_token() if _settings.EMAIL_VERIFICATION_REQUIRED else None,
            phone_verify_expires=token_expiry() if _settings.EMAIL_VERIFICATION_REQUIRED else None,
        )
        db.add(account)
        db.flush()

        # ── Assign FREE subscription (no entitlement, no license) ──
        sub = CustomerSubscription(
            customer_id=account.id,
            plan=SubscriptionPlan.FREE.value,
            status=SubscriptionStatus.ACTIVE.value,
        )
        db.add(sub)
        db.commit()
        db.refresh(account)
        logger.info("Customer registered: %s", account.email)

        # ── Send emails (off the request path — SMTP can hang) ──
        # Capture plain values now: the ORM object's session may be
        # closed by the time the thread runs.
        _email = account.email
        _first_name = account.first_name
        _verify_token = account.email_verify_token if _settings.EMAIL_VERIFICATION_REQUIRED else None

        def _send_registration_emails() -> None:
            try:
                if _verify_token:
                    # Verification required — hold off on the welcome/download
                    # email until the address is actually confirmed.
                    send_email_verification(_email, _first_name, _verify_token)
                else:
                    send_account_created(_email, _first_name)
            except Exception:
                logger.exception("Failed to send registration emails to %s", _email)

        threading.Thread(target=_send_registration_emails, daemon=True).start()

        return _to_response(account), _issue_tokens(account)

    @staticmethod
    def login(
        db: Session,
        identifier: str,
        password: str,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> tuple[CustomerResponse, TokenResponse | None, str | None]:
        """Authenticate a customer and issue tokens.

        The ``identifier`` can be either an email address or a phone number.
        The method auto-detects which type it is.

        Returns ``(customer, tokens, pre_2fa_token)``. When the account has
        TOTP enabled, ``tokens`` is ``None`` and ``pre_2fa_token`` holds a
        short-lived proof-of-password token that must be exchanged via
        ``complete_2fa_login``.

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

        if account.account_status == AccountStatus.DELETED.value:
            raise ValueError("Invalid credentials")

        if account.account_status == AccountStatus.DISABLED.value:
            raise ValueError("This account has been disabled. Contact support.")

        if account.account_status == AccountStatus.SUSPENDED.value:
            raise ValueError("This account has been suspended. Contact support.")

        if account.account_status == AccountStatus.PENDING_EMAIL_VERIFICATION.value:
            if _settings.EMAIL_VERIFICATION_REQUIRED:
                raise ValueError("Please verify your email address before signing in.")
            # Email verification disabled — auto-activate
            account.account_status = AccountStatus.ACTIVE.value
            account.email_verified = True

        if _is_locked(account):
            remaining = _utcnow(account.account_locked_until) - _utcnow(datetime.now(dt_timezone.utc))
            raise ValueError(
                f"Account locked due to too many failed attempts. "
                f"Try again in {int(remaining.total_seconds() / 60)} minutes."
            )

        if not verify_password(password, account.password_hash):
            account.failed_login_attempts += 1
            account.last_failed_login = datetime.now(dt_timezone.utc)
            if account.failed_login_attempts >= MAX_ATTEMPTS:
                account.account_locked_until = datetime.now(dt_timezone.utc) + timedelta(minutes=LOCK_MINUTES)
                account.account_status = AccountStatus.LOCKED.value
                logger.warning("Customer locked: %s (attempts=%d)", account.email, account.failed_login_attempts)
            db.commit()
            raise ValueError("Invalid credentials")

        # Password verified — if 2FA is on, hand out a pre-2FA token
        # instead of session tokens. Login state is only finalized after
        # the TOTP code verifies (see complete_2fa_login).
        if account.totp_enabled and account.totp_secret:
            db.commit()  # persist any status changes above
            db.refresh(account)
            return (
                _to_response(account),
                None,
                create_pre_2fa_token(account.id, account.email),
            )

        # Success — reset counters and security fields
        account.failed_login_attempts = 0
        account.account_locked_until = None
        account.last_login = datetime.now(dt_timezone.utc)
        account.last_login_ip = ip
        account.last_login_user_agent = user_agent
        # Restore status from LOCKED back to appropriate value
        if account.account_status == AccountStatus.LOCKED.value:
            if _settings.EMAIL_VERIFICATION_REQUIRED and not account.email_verified:
                account.account_status = AccountStatus.PENDING_EMAIL_VERIFICATION.value
            else:
                account.account_status = AccountStatus.ACTIVE.value
        db.commit()
        db.refresh(account)
        logger.info("Customer logged in: %s", account.email)
        return _to_response(account), _issue_tokens(account), None

    @staticmethod
    def complete_2fa_login(
        db: Session,
        pre_2fa_token: str,
        code: str,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> tuple[CustomerResponse, TokenResponse]:
        """Finish a 2FA login — verify the TOTP code and issue tokens.

        Raises:
            ValueError: If the pre-2FA token or TOTP code is invalid.
        """
        from jwt import ExpiredSignatureError, InvalidTokenError

        try:
            payload = decode_token(pre_2fa_token)
        except ExpiredSignatureError:
            raise ValueError("Login session expired. Please sign in again.")
        except InvalidTokenError:
            raise ValueError("Invalid login session. Please sign in again.")
        if payload.get("type") != "pre_2fa":
            raise ValueError("Invalid login session. Please sign in again.")

        account = db.execute(
            select(CustomerAccount).where(CustomerAccount.id == payload["sub"])
        ).scalar_one_or_none()
        if account is None or not account.totp_enabled:
            raise ValueError("Invalid login session. Please sign in again.")

        # Enforce the same lockout as password login — otherwise the
        # pre_2fa token becomes an unthrottled TOTP brute-force oracle.
        if _is_locked(account):
            raise ValueError("Too many failed attempts. Account is temporarily locked.")

        if not verify_totp(account.totp_secret, code):
            account.failed_login_attempts += 1
            account.last_failed_login = datetime.now(dt_timezone.utc)
            if account.failed_login_attempts >= MAX_ATTEMPTS:
                account.account_locked_until = (
                    datetime.now(dt_timezone.utc) + timedelta(minutes=LOCK_MINUTES)
                )
                account.account_status = AccountStatus.LOCKED.value
            db.commit()
            raise ValueError("Invalid authentication code.")

        account.failed_login_attempts = 0
        account.account_locked_until = None
        account.last_login = datetime.now(dt_timezone.utc)
        account.last_login_ip = ip
        account.last_login_user_agent = user_agent
        if account.account_status == AccountStatus.LOCKED.value:
            account.account_status = AccountStatus.ACTIVE.value
        db.commit()
        db.refresh(account)
        logger.info("Customer logged in via 2FA: %s", account.email)
        return _to_response(account), _issue_tokens(account)

    @staticmethod
    def setup_2fa(db: Session, account: CustomerAccount) -> tuple[str, str]:
        """Generate a fresh TOTP secret for enrolment (not yet enabled)."""
        secret = generate_secret()
        account.totp_secret = secret
        account.totp_enabled = False
        db.commit()
        return secret, provisioning_uri(secret, account.email)

    @staticmethod
    def enable_2fa(db: Session, account: CustomerAccount, code: str) -> None:
        """Enable 2FA after the user proves possession with a valid code."""
        if not account.totp_secret:
            raise ValueError("Run 2FA setup first.")
        if not verify_totp(account.totp_secret, code):
            raise ValueError("Invalid authentication code.")
        account.totp_enabled = True
        db.commit()
        logger.info("2FA enabled for customer: %s", account.email)

    @staticmethod
    def disable_2fa(db: Session, account: CustomerAccount, password: str) -> None:
        """Disable 2FA — requires the account password as confirmation."""
        if not account.totp_enabled:
            raise ValueError("Two-factor authentication is not enabled.")
        if not verify_password(password, account.password_hash):
            raise ValueError("Incorrect password.")
        account.totp_enabled = False
        account.totp_secret = None
        db.commit()
        logger.info("2FA disabled for customer: %s", account.email)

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
        if account.account_status in (AccountStatus.DISABLED.value, AccountStatus.DELETED.value):
            raise ValueError("This account has been disabled.")

        # Tokens issued before the last password change/reset are stale —
        # without this, a stolen refresh token survives password changes
        # for up to JWT_REFRESH_TOKEN_EXPIRE_DAYS.
        iat = payload.get("iat")
        if iat is not None and account.last_password_change is not None:
            cutoff = _utcnow(account.last_password_change).timestamp()
            # 60s slack: tokens minted in the same instant as a password
            # change (e.g. registration) are still valid.
            if float(iat) < cutoff - 60:
                raise ValueError("Session is no longer valid. Please log in again.")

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
        theme_preference: str | None = None,
        notification_preferences: dict | None = None,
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
        if theme_preference is not None:
            account.theme_preference = theme_preference
        if notification_preferences is not None:
            account.notification_preferences = notification_preferences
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
        account.last_password_change = datetime.now(dt_timezone.utc)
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
        if account.account_status == AccountStatus.DELETED.value:
            return None
        token = generate_secure_token()
        account.password_reset_token = token
        account.password_reset_expires = token_expiry()
        db.commit()
        logger.info("Password reset requested: %s", account.email)

        # Async send — a synchronous SMTP/HTTP call makes forgot_password
        # measurably slower for existing accounts, defeating the
        # always-200 anti-enumeration contract.
        _email, _first, _token = account.email, account.first_name, token
        def _send_reset() -> None:
            try:
                send_password_reset(_email, _first, _token)
            except Exception:
                logger.exception("Failed to send password reset to %s", _email)
        threading.Thread(target=_send_reset, daemon=True).start()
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
        account.account_locked_until = None
        account.last_password_change = datetime.now(dt_timezone.utc)
        if account.account_status == AccountStatus.LOCKED.value:
            account.account_status = (
                AccountStatus.ACTIVE.value
                if account.email_verified
                else AccountStatus.PENDING_EMAIL_VERIFICATION.value
            )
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
        account.email_verified_at = datetime.now(dt_timezone.utc)
        account.email_verify_token = None
        account.email_verify_expires = None
        if account.account_status == AccountStatus.PENDING_EMAIL_VERIFICATION.value:
            account.account_status = AccountStatus.ACTIVE.value
        db.commit()
        logger.info("Customer email verified: %s", account.email)

        _email = account.email
        _first_name = account.first_name

        def _send_welcome_email() -> None:
            try:
                send_account_created(_email, _first_name)
            except Exception:
                logger.exception("Failed to send welcome email to %s", _email)

        threading.Thread(target=_send_welcome_email, daemon=True).start()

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

        _email, _first, _token = account.email, account.first_name, token
        def _send_verify() -> None:
            try:
                send_email_verification(_email, _first, _token)
            except Exception:
                logger.exception("Failed to send verification email to %s", _email)
        threading.Thread(target=_send_verify, daemon=True).start()
        return token

    @staticmethod
    def delete_account(
        db: Session,
        customer_id: str,
        password: str,
    ) -> None:
        """Soft-delete a customer account.

        Sets ``account_status`` to DELETED and records ``deleted_at``.
        The record is retained for audit and future data retention compliance.

        Raises:
            ValueError: If the customer is not found or the password is wrong.
        """
        account = db.execute(
            select(CustomerAccount).where(CustomerAccount.id == customer_id)
        ).scalar_one_or_none()
        if account is None:
            raise ValueError("Customer not found.")
        if not verify_password(password, account.password_hash):
            raise ValueError("Password is incorrect.")
        account.account_status = AccountStatus.DELETED.value
        account.deleted_at = datetime.now(dt_timezone.utc)
        db.commit()
        logger.info("Customer account soft-deleted: %s", account.email)

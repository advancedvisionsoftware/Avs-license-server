"""Comprehensive tests for the Customer Authentication system.

Covers:
- Registration (success, duplicate email, duplicate phone, weak password, invalid email, invalid phone, confirm password mismatch)
- Login (success via email, success via phone, invalid credentials, locked account, disabled account, suspended account, deleted account)
- Password hashing verification
- JWT token validation
- Role separation (customer vs admin)
- Profile update (name, display_name, country, timezone, language, marketing consents, theme, notifications)
- Password change (updates last_password_change)
- Forgot/reset password flow (via email and phone identifier)
- Email verification flow (sets email_verified_at, transitions status to ACTIVE)
- Token refresh
- Protected endpoint access without token
- Account status enum (PENDING_EMAIL_VERIFICATION, ACTIVE, LOCKED, DISABLED, SUSPENDED, DELETED)
- Soft delete (account retention, login blocked after deletion)
- Login security tracking (last_failed_login, last_login_ip, last_password_change)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient


# ── Helpers ───────────────────────────────────────────────────

VALID_PASSWORD = "SecurePass123"
VALID_EMAIL = "alice@example.com"
VALID_PHONE = "+1234567890"


def _register(
    client: TestClient,
    email: str = VALID_EMAIL,
    password: str = VALID_PASSWORD,
    phone_number: str = VALID_PHONE,
    confirm_password: str | None = None,
):
    """Register a customer and return the response."""
    return client.post(
        "/api/customer/auth/register",
        json={
            "first_name": "Alice",
            "last_name": "Wonderland",
            "email": email,
            "phone_number": phone_number,
            "password": password,
            "confirm_password": confirm_password or password,
        },
    )


def _login(
    client: TestClient,
    identifier: str = VALID_EMAIL,
    password: str = VALID_PASSWORD,
):
    """Login and return the response. Identifier can be email or phone."""
    return client.post(
        "/api/customer/auth/login",
        json={"identifier": identifier, "password": password},
    )


def _auth_header(token: str) -> dict[str, str]:
    """Return an Authorization header dict."""
    return {"Authorization": f"Bearer {token}"}


# ── Registration Tests ────────────────────────────────────────


class TestRegistration:
    """Tests for POST /api/customer/auth/register."""

    def test_register_success(self, api_client: TestClient):
        r = _register(api_client)
        assert r.status_code == 201
        data = r.json()
        assert "access_token" in data
        assert "refresh_token" in data
        assert data["token_type"] == "bearer"
        assert data["expires_in"] > 0

    def test_register_duplicate_email(self, api_client: TestClient):
        _register(api_client)
        r = _register(api_client, phone_number="+9999999999")
        assert r.status_code == 409
        assert "email" in r.json()["detail"].lower()

    def test_register_duplicate_phone(self, api_client: TestClient):
        _register(api_client)
        r = _register(api_client, email="bob@example.com")
        assert r.status_code == 409
        assert "phone" in r.json()["detail"].lower()

    def test_register_password_mismatch(self, api_client: TestClient):
        r = _register(api_client, confirm_password="DifferentPass123")
        assert r.status_code == 422

    def test_register_invalid_phone_format(self, api_client: TestClient):
        r = _register(api_client, phone_number="12345")
        assert r.status_code == 422

    def test_register_phone_not_e164(self, api_client: TestClient):
        r = _register(api_client, phone_number="01234567890")
        assert r.status_code == 422

    def test_register_weak_password_no_uppercase(self, api_client: TestClient):
        r = _register(api_client, password="lowercase1")
        assert r.status_code == 422

    def test_register_weak_password_no_digit(self, api_client: TestClient):
        r = _register(api_client, password="UppercaseNo")
        assert r.status_code == 422

    def test_register_weak_password_too_short(self, api_client: TestClient):
        r = _register(api_client, password="Short1")
        assert r.status_code == 422

    def test_register_invalid_email(self, api_client: TestClient):
        r = _register(api_client, email="not-an-email")
        assert r.status_code == 422

    def test_register_missing_first_name(self, api_client: TestClient):
        r = api_client.post(
            "/api/customer/auth/register",
            json={
                "last_name": "Doe",
                "email": "jane@example.com",
                "phone_number": "+1987654321",
                "password": VALID_PASSWORD,
                "confirm_password": VALID_PASSWORD,
            },
        )
        assert r.status_code == 422

    def test_register_missing_phone(self, api_client: TestClient):
        r = api_client.post(
            "/api/customer/auth/register",
            json={
                "first_name": "Jane",
                "last_name": "Doe",
                "email": "jane@example.com",
                "password": VALID_PASSWORD,
                "confirm_password": VALID_PASSWORD,
            },
        )
        assert r.status_code == 422

    def test_register_with_profile_fields(self, api_client: TestClient):
        r = api_client.post(
            "/api/customer/auth/register",
            json={
                "first_name": "Alice",
                "last_name": "Wonderland",
                "email": "alice2@example.com",
                "phone_number": "+1111111111",
                "password": VALID_PASSWORD,
                "confirm_password": VALID_PASSWORD,
                "display_name": "AliceW",
                "country": "US",
                "timezone": "America/New_York",
                "preferred_language": "en",
                "marketing_email_consent": True,
                "marketing_sms_consent": False,
            },
        )
        assert r.status_code == 201
        # Verify profile fields via /me
        tokens = r.json()
        r2 = api_client.get("/api/customer/me", headers=_auth_header(tokens["access_token"]))
        data = r2.json()
        assert data["display_name"] == "AliceW"
        assert data["country"] == "US"
        assert data["timezone"] == "America/New_York"
        assert data["preferred_language"] == "en"
        assert data["marketing_email_consent"] is True
        assert data["marketing_sms_consent"] is False


# ── Login Tests ───────────────────────────────────────────────


class TestLogin:
    """Tests for POST /api/customer/auth/login."""

    def test_login_success_via_email(self, api_client: TestClient):
        _register(api_client)
        r = _login(api_client, identifier=VALID_EMAIL)
        assert r.status_code == 200
        data = r.json()
        assert "access_token" in data
        assert "refresh_token" in data

    def test_login_success_via_phone(self, api_client: TestClient):
        _register(api_client)
        r = _login(api_client, identifier=VALID_PHONE)
        assert r.status_code == 200
        data = r.json()
        assert "access_token" in data
        assert "refresh_token" in data

    def test_login_invalid_password(self, api_client: TestClient):
        _register(api_client)
        r = _login(api_client, password="WrongPassword123")
        assert r.status_code == 401
        assert "invalid" in r.json()["detail"].lower()

    def test_login_nonexistent_email(self, api_client: TestClient):
        r = _login(api_client, identifier="nobody@example.com")
        assert r.status_code == 401

    def test_login_nonexistent_phone(self, api_client: TestClient):
        r = _login(api_client, identifier="+0000000000")
        assert r.status_code == 401

    def test_login_disabled_account(self, api_client: TestClient, db_session):
        _register(api_client)
        from app.models.customer_account import CustomerAccount
        from sqlalchemy import select

        account = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
        ).scalar_one()
        account.account_status = "DISABLED"
        db_session.commit()

        r = _login(api_client)
        assert r.status_code == 401
        assert "disabled" in r.json()["detail"].lower()

    def test_login_suspended_account(self, api_client: TestClient, db_session):
        _register(api_client)
        from app.models.customer_account import CustomerAccount
        from sqlalchemy import select

        account = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
        ).scalar_one()
        account.account_status = "SUSPENDED"
        db_session.commit()

        r = _login(api_client)
        assert r.status_code == 401
        assert "suspended" in r.json()["detail"].lower()

    def test_login_deleted_account_returns_invalid_credentials(self, api_client: TestClient, db_session):
        _register(api_client)
        from app.models.customer_account import CustomerAccount
        from sqlalchemy import select

        account = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
        ).scalar_one()
        account.account_status = "DELETED"
        account.deleted_at = datetime.now(timezone.utc)
        db_session.commit()

        r = _login(api_client)
        assert r.status_code == 401
        assert "invalid" in r.json()["detail"].lower()

    def test_login_rate_limiting_locks_account(self, api_client: TestClient):
        """After 5 failed attempts, the account should be locked."""
        _register(api_client)
        for _ in range(5):
            r = _login(api_client, password="WrongPass123")
            assert r.status_code == 401
        # 6th attempt should still fail with locked message
        r = _login(api_client, password="WrongPass123")
        assert r.status_code == 401
        assert "locked" in r.json()["detail"].lower()

    def test_login_resets_failed_attempts_on_success(self, api_client: TestClient):
        _register(api_client)
        # 3 failed attempts (below the limit of 5)
        for _ in range(3):
            _login(api_client, password="WrongPass123")
        # Successful login
        r = _login(api_client)
        assert r.status_code == 200
        # Subsequent wrong password should not be locked
        r = _login(api_client, password="WrongPass123")
        assert r.status_code == 401
        assert "locked" not in r.json()["detail"].lower()

    def test_login_rate_limiting_works_with_phone_identifier(self, api_client: TestClient):
        """Rate limiting should work when logging in via phone number."""
        _register(api_client)
        for _ in range(5):
            r = _login(api_client, identifier=VALID_PHONE, password="WrongPass123")
            assert r.status_code == 401
        r = _login(api_client, identifier=VALID_PHONE, password="WrongPass123")
        assert r.status_code == 401
        assert "locked" in r.json()["detail"].lower()

    def test_login_failed_records_last_failed_login(self, api_client: TestClient, db_session):
        """Failed login should set last_failed_login timestamp."""
        _register(api_client)
        _login(api_client, password="WrongPass123")
        from app.models.customer_account import CustomerAccount
        from sqlalchemy import select

        account = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
        ).scalar_one()
        assert account.last_failed_login is not None
        assert account.failed_login_attempts == 1

    def test_login_success_records_ip_and_user_agent(self, api_client: TestClient, db_session):
        """Successful login should record IP and user agent."""
        _register(api_client)
        _login(api_client)
        from app.models.customer_account import CustomerAccount
        from sqlalchemy import select

        account = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
        ).scalar_one()
        assert account.last_login_ip is not None
        assert account.last_login_user_agent is not None

    def test_login_success_restores_locked_status(self, api_client: TestClient, db_session):
        """After lock expires, successful login should restore status from LOCKED."""
        _register(api_client)
        from app.models.customer_account import AccountStatus, CustomerAccount
        from sqlalchemy import select

        account = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
        ).scalar_one()
        account.account_status = AccountStatus.LOCKED.value
        account.account_locked_until = datetime.now(timezone.utc) - timedelta(minutes=1)
        db_session.commit()

        r = _login(api_client)
        assert r.status_code == 200

        db_session.refresh(account)
        assert account.account_status == AccountStatus.PENDING_EMAIL_VERIFICATION.value


# ── Password Hashing Tests ────────────────────────────────────


class TestPasswordHashing:
    """Verify passwords are hashed with bcrypt and never stored in plain text."""

    def test_password_is_hashed(self, api_client: TestClient, db_session):
        _register(api_client, password=VALID_PASSWORD)
        from app.models.customer_account import CustomerAccount
        from sqlalchemy import select

        account = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
        ).scalar_one()
        assert account.password_hash != VALID_PASSWORD
        assert account.password_hash.startswith("$2b$")

    def test_password_hash_is_verified(self, api_client: TestClient):
        _register(api_client, password=VALID_PASSWORD)
        r = _login(api_client, password=VALID_PASSWORD)
        assert r.status_code == 200


# ── JWT / Token Tests ─────────────────────────────────────────


class TestJWT:
    """Tests for JWT token validation."""

    def test_protected_endpoint_without_token(self, api_client: TestClient):
        r = api_client.get("/api/customer/me")
        assert r.status_code == 401

    def test_protected_endpoint_with_invalid_token(self, api_client: TestClient):
        r = api_client.get("/api/customer/me", headers=_auth_header("invalid.jwt.token"))
        assert r.status_code == 401

    def test_protected_endpoint_with_valid_token(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.get("/api/customer/me", headers=_auth_header(tokens["access_token"]))
        assert r.status_code == 200
        data = r.json()
        assert data["email"] == VALID_EMAIL
        assert data["role"] == "CUSTOMER"

    def test_refresh_token_works(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.post(
            "/api/customer/auth/refresh",
            json={"refresh_token": tokens["refresh_token"]},
        )
        assert r.status_code == 200
        data = r.json()
        assert "access_token" in data
        assert "refresh_token" in data

    def test_refresh_with_access_token_fails(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.post(
            "/api/customer/auth/refresh",
            json={"refresh_token": tokens["access_token"]},
        )
        assert r.status_code == 401

    def test_refresh_with_invalid_token_fails(self, api_client: TestClient):
        r = api_client.post(
            "/api/customer/auth/refresh",
            json={"refresh_token": "invalid-token"},
        )
        assert r.status_code == 401


# ── Role Separation Tests ─────────────────────────────────────


class TestRoleSeparation:
    """Verify customer tokens have role=CUSTOMER and cannot access admin endpoints."""

    def test_customer_token_has_customer_role(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.get("/api/customer/me", headers=_auth_header(tokens["access_token"]))
        assert r.status_code == 200
        assert r.json()["role"] == "CUSTOMER"

    def test_admin_endpoints_not_accessible_with_customer_token(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        # Admin API requires session-based auth, not JWT
        r = api_client.get("/admin/api/dashboard", headers=_auth_header(tokens["access_token"]))
        assert r.status_code == 401


# ── Profile Tests ─────────────────────────────────────────────


class TestProfile:
    """Tests for GET /api/customer/me and PUT /api/customer/profile."""

    def test_get_me(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.get("/api/customer/me", headers=_auth_header(tokens["access_token"]))
        assert r.status_code == 200
        data = r.json()
        assert data["email"] == VALID_EMAIL
        assert data["phone_number"] == VALID_PHONE
        assert data["first_name"] == "Alice"
        assert data["last_name"] == "Wonderland"
        assert data["email_verified"] is False
        assert data["phone_verified"] is False
        assert data["account_status"] == "PENDING_EMAIL_VERIFICATION"
        assert data["role"] == "CUSTOMER"
        assert data["theme_preference"] == "system"
        assert data["email_verified_at"] is None
        assert data["phone_verified_at"] is None
        assert data["last_password_change"] is not None

    def test_update_profile(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.put(
            "/api/customer/profile",
            json={"first_name": "Bob", "last_name": "Builder"},
            headers=_auth_header(tokens["access_token"]),
        )
        assert r.status_code == 200
        data = r.json()
        assert data["first_name"] == "Bob"
        assert data["last_name"] == "Builder"

    def test_update_profile_partial(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.put(
            "/api/customer/profile",
            json={"first_name": "Charlie"},
            headers=_auth_header(tokens["access_token"]),
        )
        assert r.status_code == 200
        data = r.json()
        assert data["first_name"] == "Charlie"
        assert data["last_name"] == "Wonderland"  # unchanged

    def test_update_profile_extended_fields(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.put(
            "/api/customer/profile",
            json={
                "display_name": "AliceW",
                "country": "GB",
                "timezone": "Europe/London",
                "preferred_language": "es",
                "marketing_email_consent": True,
                "marketing_sms_consent": True,
                "theme_preference": "dark",
                "notification_preferences": {"email": True, "sms": False, "push": True},
            },
            headers=_auth_header(tokens["access_token"]),
        )
        assert r.status_code == 200
        data = r.json()
        assert data["display_name"] == "AliceW"
        assert data["country"] == "GB"
        assert data["timezone"] == "Europe/London"
        assert data["preferred_language"] == "es"
        assert data["marketing_email_consent"] is True
        assert data["marketing_sms_consent"] is True
        assert data["theme_preference"] == "dark"
        assert data["notification_preferences"] == {"email": True, "sms": False, "push": True}


# ── Change Password Tests ─────────────────────────────────────


class TestChangePassword:
    """Tests for POST /api/customer/change-password."""

    def test_change_password_success(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.post(
            "/api/customer/change-password",
            json={
                "current_password": VALID_PASSWORD,
                "new_password": "NewSecurePass456",
            },
            headers=_auth_header(tokens["access_token"]),
        )
        assert r.status_code == 200
        # Old password should no longer work
        r = _login(api_client)
        assert r.status_code == 401
        # New password should work
        r = _login(api_client, password="NewSecurePass456")
        assert r.status_code == 200

    def test_change_password_updates_last_password_change(self, api_client: TestClient, db_session):
        _register(api_client)
        tokens = _login(api_client).json()
        from app.models.customer_account import CustomerAccount
        from sqlalchemy import select

        account = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
        ).scalar_one()
        original_ts = account.last_password_change

        import time
        time.sleep(0.01)

        api_client.post(
            "/api/customer/change-password",
            json={
                "current_password": VALID_PASSWORD,
                "new_password": "NewSecurePass456",
            },
            headers=_auth_header(tokens["access_token"]),
        )

        db_session.refresh(account)
        assert account.last_password_change is not None
        assert account.last_password_change != original_ts

    def test_change_password_wrong_current(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.post(
            "/api/customer/change-password",
            json={
                "current_password": "WrongCurrent123",
                "new_password": "NewSecurePass456",
            },
            headers=_auth_header(tokens["access_token"]),
        )
        assert r.status_code == 400

    def test_change_password_weak_new(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.post(
            "/api/customer/change-password",
            json={
                "current_password": VALID_PASSWORD,
                "new_password": "weak",
            },
            headers=_auth_header(tokens["access_token"]),
        )
        assert r.status_code == 422


# ── Forgot/Reset Password Tests ───────────────────────────────


class TestForgotResetPassword:
    """Tests for forgot-password and reset-password flow."""

    def test_forgot_password_returns_success(self, api_client: TestClient):
        _register(api_client)
        r = api_client.post(
            "/api/customer/auth/forgot-password",
            json={"identifier": VALID_EMAIL},
        )
        assert r.status_code == 200
        assert "sent" in r.json()["message"].lower()

    def test_forgot_password_via_phone(self, api_client: TestClient):
        _register(api_client)
        r = api_client.post(
            "/api/customer/auth/forgot-password",
            json={"identifier": VALID_PHONE},
        )
        assert r.status_code == 200
        assert "sent" in r.json()["message"].lower()

    def test_forgot_password_nonexistent_email_returns_success(self, api_client: TestClient):
        """Should not leak whether email exists."""
        r = api_client.post(
            "/api/customer/auth/forgot-password",
            json={"identifier": "nobody@example.com"},
        )
        assert r.status_code == 200

    def test_reset_password_success(self, api_client: TestClient, db_session):
        _register(api_client)
        # Request reset
        api_client.post(
            "/api/customer/auth/forgot-password",
            json={"identifier": VALID_EMAIL},
        )
        # Get the token from the DB
        from app.models.customer_account import CustomerAccount
        from sqlalchemy import select

        account = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
        ).scalar_one()
        token = account.password_reset_token
        assert token is not None

        # Reset password
        r = api_client.post(
            "/api/customer/auth/reset-password",
            json={"token": token, "new_password": "BrandNewPass789"},
        )
        assert r.status_code == 200

        # New password works
        r = _login(api_client, password="BrandNewPass789")
        assert r.status_code == 200

    def test_reset_password_invalid_token(self, api_client: TestClient):
        r = api_client.post(
            "/api/customer/auth/reset-password",
            json={"token": "invalid-token", "new_password": "BrandNewPass789"},
        )
        assert r.status_code == 400

    def test_reset_password_clears_token(self, api_client: TestClient, db_session):
        _register(api_client)
        api_client.post(
            "/api/customer/auth/forgot-password",
            json={"identifier": VALID_EMAIL},
        )
        from app.models.customer_account import CustomerAccount
        from sqlalchemy import select

        account = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
        ).scalar_one()
        token = account.password_reset_token

        api_client.post(
            "/api/customer/auth/reset-password",
            json={"token": token, "new_password": "BrandNewPass789"},
        )

        db_session.refresh(account)
        assert account.password_reset_token is None
        assert account.password_reset_expires is None


# ── Email Verification Tests ──────────────────────────────────


class TestEmailVerification:
    """Tests for email verification flow."""

    def test_verify_email_success(self, api_client: TestClient, db_session):
        _register(api_client)
        from app.models.customer_account import CustomerAccount
        from sqlalchemy import select

        account = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
        ).scalar_one()
        token = account.email_verify_token
        assert token is not None

        r = api_client.post(
            "/api/customer/auth/verify-email",
            json={"token": token},
        )
        assert r.status_code == 200

        db_session.refresh(account)
        assert account.email_verified is True
        assert account.email_verified_at is not None
        assert account.email_verify_token is None
        assert account.account_status == "ACTIVE"

    def test_verify_email_invalid_token(self, api_client: TestClient):
        r = api_client.post(
            "/api/customer/auth/verify-email",
            json={"token": "invalid-token"},
        )
        assert r.status_code == 400

    def test_verify_email_already_verified(self, api_client: TestClient, db_session):
        _register(api_client)
        from app.models.customer_account import CustomerAccount
        from sqlalchemy import select

        account = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
        ).scalar_one()
        token = account.email_verify_token

        # Verify once
        api_client.post(
            "/api/customer/auth/verify-email",
            json={"token": token},
        )

        # Second attempt with the same (now-cleared) token should fail
        r = api_client.post(
            "/api/customer/auth/verify-email",
            json={"token": token},
        )
        assert r.status_code == 400

    def test_resend_verification(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.post(
            "/api/customer/auth/resend-verification",
            headers=_auth_header(tokens["access_token"]),
        )
        assert r.status_code == 200


def test_register_sets_registration_audit_fields(api_client: TestClient, db_session):
    """Registration should capture IP and user agent from the request."""
    _register(api_client)
    from app.models.customer_account import CustomerAccount
    from sqlalchemy import select

    account = db_session.execute(
        select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
    ).scalar_one()
    assert account.registration_ip is not None
    assert account.registration_user_agent is not None


class TestSoftDelete:
    """Tests for DELETE /api/customer/account (soft delete)."""

    def test_soft_delete_success(self, api_client: TestClient, db_session):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.request(
            "DELETE",
            "/api/customer/account",
            json={"password": VALID_PASSWORD},
            headers=_auth_header(tokens["access_token"]),
        )
        assert r.status_code == 200
        assert "deleted" in r.json()["message"].lower()

        from app.models.customer_account import CustomerAccount
        from sqlalchemy import select

        account = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
        ).scalar_one()
        assert account.account_status == "DELETED"
        assert account.deleted_at is not None

    def test_soft_delete_wrong_password(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.request(
            "DELETE",
            "/api/customer/account",
            json={"password": "WrongPassword123"},
            headers=_auth_header(tokens["access_token"]),
        )
        assert r.status_code == 400

    def test_soft_delete_blocks_login(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        api_client.request(
            "DELETE",
            "/api/customer/account",
            json={"password": VALID_PASSWORD},
            headers=_auth_header(tokens["access_token"]),
        )
        r = _login(api_client)
        assert r.status_code == 401
        assert "invalid" in r.json()["detail"].lower()

    def test_soft_delete_blocks_token_refresh(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        api_client.request(
            "DELETE",
            "/api/customer/account",
            json={"password": VALID_PASSWORD},
            headers=_auth_header(tokens["access_token"]),
        )
        r = api_client.post(
            "/api/customer/auth/refresh",
            json={"refresh_token": tokens["refresh_token"]},
        )
        assert r.status_code == 401

    def test_soft_delete_blocks_forgot_password(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        api_client.request(
            "DELETE",
            "/api/customer/account",
            json={"password": VALID_PASSWORD},
            headers=_auth_header(tokens["access_token"]),
        )
        r = api_client.post(
            "/api/customer/auth/forgot-password",
            json={"identifier": VALID_EMAIL},
        )
        assert r.status_code == 200  # Always returns success
        # But no token should be set in DB
        from app.models.customer_account import CustomerAccount
        from sqlalchemy import select
        from app.database.connection import SessionLocal

        with SessionLocal() as session:
            account = session.execute(
                select(CustomerAccount).where(CustomerAccount.email == VALID_EMAIL)
            ).scalar_one()
            assert account.password_reset_token is None


# ── Logout Tests ──────────────────────────────────────────────


class TestLogout:
    """Tests for POST /api/customer/auth/logout."""

    def test_logout_requires_auth(self, api_client: TestClient):
        r = api_client.post("/api/customer/auth/logout")
        assert r.status_code == 401

    def test_logout_success(self, api_client: TestClient):
        _register(api_client)
        tokens = _login(api_client).json()
        r = api_client.post(
            "/api/customer/auth/logout",
            headers=_auth_header(tokens["access_token"]),
        )
        assert r.status_code == 200
        assert "logged out" in r.json()["message"].lower()

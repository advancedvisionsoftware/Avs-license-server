"""Pydantic schemas for Customer Authentication API endpoints."""

from __future__ import annotations

import re
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator


# ── Validators ────────────────────────────────────────────────

_E164_RE = re.compile(r"^\+\d{6,15}$")


def _validate_password(v: str) -> str:
    """Shared password strength validator."""
    if len(v) < 8:
        raise ValueError("Password must be at least 8 characters")
    if not any(c.isupper() for c in v):
        raise ValueError("Password must contain at least one uppercase letter")
    if not any(c.islower() for c in v):
        raise ValueError("Password must contain at least one lowercase letter")
    if not any(c.isdigit() for c in v):
        raise ValueError("Password must contain at least one digit")
    return v


def _validate_phone(v: str) -> str:
    """Validate phone number is in E.164 format (e.g. +1234567890)."""
    if not _E164_RE.match(v):
        raise ValueError(
            "Phone number must be in E.164 format (e.g. +1234567890)"
        )
    return v


# ── Auth ──────────────────────────────────────────────────────


class RegisterRequest(BaseModel):
    """Request body for POST /api/customer/auth/register."""

    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    phone_number: str = Field(..., min_length=7, max_length=20)
    password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)
    display_name: str | None = Field(None, max_length=100)
    country: str | None = Field(None, min_length=2, max_length=2)
    timezone: str | None = Field(None, max_length=50)
    preferred_language: str | None = Field(None, max_length=10)
    marketing_email_consent: bool = False
    marketing_sms_consent: bool = False

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        return _validate_password(v)

    @field_validator("phone_number")
    @classmethod
    def validate_phone_format(cls, v: str) -> str:
        return _validate_phone(v)

    @model_validator(mode="after")
    def passwords_match(self) -> "RegisterRequest":
        if self.password != self.confirm_password:
            raise ValueError("Password and confirm password do not match")
        return self


class LoginRequest(BaseModel):
    """Request body for POST /api/customer/auth/login.

    The ``identifier`` field accepts either an email address or a phone number.
    The service layer determines which type it is and looks up the account
    accordingly.

    Optional device identity fields let the desktop app register/activate
    the device on login — whoever signs in on a PC becomes the active
    device owner in the backend.
    """

    identifier: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1)
    device_fingerprint: str | None = Field(None, description="Unique device fingerprint (e.g. HWID)")
    mac_address: str | None = None
    device_name: str | None = None
    windows_version: str | None = None
    app_version: str | None = None


class TokenResponse(BaseModel):
    """Response containing JWT tokens."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(..., description="Access token expiry in seconds")


class LoginTokenResponse(TokenResponse):
    """Response containing JWT tokens and customer info (for desktop app login)."""

    customer: CustomerResponse


class LoginResponse(BaseModel):
    """Login response — either full tokens or a 2FA challenge.

    When the account has TOTP enabled, ``requires_2fa`` is true and the
    client must POST ``pre_2fa_token`` + code to ``/auth/login/2fa``.
    """

    access_token: str = ""
    refresh_token: str = ""
    token_type: str = "bearer"
    expires_in: int = 0
    customer: "CustomerResponse | None" = None
    device_fingerprint: str | None = Field(None, description="Unique device fingerprint (e.g. HWID)")
    mac_address: str | None = None
    device_name: str | None = None
    windows_version: str | None = None
    app_version: str | None = None
    requires_2fa: bool = False
    pre_2fa_token: str | None = None


class Login2FARequest(BaseModel):
    """Request body for POST /api/customer/auth/login/2fa."""

    pre_2fa_token: str
    code: str = Field(..., min_length=6, max_length=8)


class TwoFactorSetupResponse(BaseModel):
    """Fresh TOTP secret + otpauth URI for authenticator enrolment."""

    secret: str
    uri: str


class TwoFactorConfirmRequest(BaseModel):
    """Confirm 2FA enrolment with a code from the authenticator app."""

    code: str = Field(..., min_length=6, max_length=8)


class TwoFactorDisableRequest(BaseModel):
    """Disable 2FA — requires the account password."""

    password: str = Field(..., min_length=1)


class CustomerRefreshRequest(BaseModel):
    """Request body for POST /api/customer/auth/refresh."""

    refresh_token: str


class ForgotPasswordRequest(BaseModel):
    """Request body for POST /api/customer/auth/forgot-password.

    Accepts either an email or phone number as the identifier.
    """

    identifier: str = Field(..., min_length=3, max_length=255)


class ResetPasswordRequest(BaseModel):
    """Request body for POST /api/customer/auth/reset-password."""

    token: str
    new_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        return _validate_password(v)


class VerifyEmailRequest(BaseModel):
    """Request body for POST /api/customer/auth/verify-email."""

    token: str


class ChangePasswordRequest(BaseModel):
    """Request body for POST /api/customer/change-password."""

    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        return _validate_password(v)


class UpdateProfileRequest(BaseModel):
    """Request body for PUT /api/customer/profile."""

    first_name: str | None = Field(None, min_length=1, max_length=100)
    last_name: str | None = Field(None, min_length=1, max_length=100)
    display_name: str | None = Field(None, max_length=100)
    country: str | None = Field(None, min_length=2, max_length=2)
    timezone: str | None = Field(None, max_length=50)
    preferred_language: str | None = Field(None, max_length=10)
    marketing_email_consent: bool | None = None
    marketing_sms_consent: bool | None = None
    theme_preference: str | None = Field(None, max_length=20)
    notification_preferences: dict | None = None


# ── Responses ─────────────────────────────────────────────────


class DeleteAccountRequest(BaseModel):
    """Request body for DELETE /api/customer/account."""

    password: str = Field(..., min_length=1)


class CustomerResponse(BaseModel):
    """Public customer representation (no sensitive fields)."""

    id: str
    email: str
    phone_number: str
    first_name: str
    last_name: str
    display_name: str | None
    email_verified: bool
    phone_verified: bool
    email_verified_at: datetime | None
    phone_verified_at: datetime | None
    account_status: str
    role: str
    country: str | None
    timezone: str | None
    preferred_language: str | None
    marketing_email_consent: bool
    marketing_sms_consent: bool
    theme_preference: str | None
    notification_preferences: dict | None
    last_login: datetime | None
    last_login_ip: str | None
    last_password_change: datetime | None
    totp_enabled: bool = False
    created_at: datetime


class MessageResponse(BaseModel):
    """Generic message response."""

    message: str


class ErrorResponse(BaseModel):
    """Error response."""

    detail: str
    error_code: str | None = None


# ── Support Tickets ──────────────────────────────────────────


class TicketCreateRequest(BaseModel):
    """Create a new support ticket."""

    subject: str = Field(..., min_length=3, max_length=255)
    category: str = Field(default="general", max_length=50)
    message: str = Field(..., min_length=10, max_length=10000)


class TicketReplyRequest(BaseModel):
    """Add a reply to an existing ticket."""

    message: str = Field(..., min_length=1, max_length=10000)


class TicketMessageResponse(BaseModel):
    """A single message in a ticket thread."""

    id: int
    sender_type: str
    sender_name: str
    body: str
    created_at: datetime


class TicketResponse(BaseModel):
    """A support ticket (summary or detail)."""

    id: int
    ticket_number: str
    subject: str
    category: str
    status: str
    priority: str
    created_at: datetime
    updated_at: datetime
    messages: list[TicketMessageResponse] = []

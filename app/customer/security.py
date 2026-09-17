"""Security utilities for Customer Authentication.

Provides:
- Password hashing with bcrypt
- JWT access and refresh token creation/verification
- Secure token generation for email verification and password reset
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from jwt.exceptions import InvalidTokenError, ExpiredSignatureError

from app.config.settings import get_settings

_settings = get_settings()


# ── Password Hashing ──────────────────────────────────────────


def hash_password(plain_password: str) -> str:
    """Hash a password using bcrypt with a random salt."""
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(plain_password.encode("utf-8"), salt)
    return hashed.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain-text password against a bcrypt hash."""
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"), hashed_password.encode("utf-8")
        )
    except (ValueError, TypeError):
        return False


# ── JWT Tokens ────────────────────────────────────────────────


def create_access_token(
    customer_id: str,
    email: str,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """Create a short-lived JWT access token."""
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=_settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    payload: dict[str, Any] = {
        "sub": customer_id,
        "email": email,
        "role": "CUSTOMER",
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, _settings.JWT_SECRET_KEY, algorithm=_settings.JWT_ALGORITHM)


def create_refresh_token(customer_id: str, email: str) -> str:
    """Create a long-lived JWT refresh token."""
    now = datetime.now(timezone.utc)
    expire = now + timedelta(days=_settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS)
    payload: dict[str, Any] = {
        "sub": customer_id,
        "email": email,
        "role": "CUSTOMER",
        "type": "refresh",
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, _settings.JWT_SECRET_KEY, algorithm=_settings.JWT_ALGORITHM)


def create_pre_2fa_token(customer_id: str, email: str) -> str:
    """Short-lived token proving password auth passed; TOTP still required.

    Only accepted by the ``/auth/login/2fa`` endpoint — it cannot be used
    as an access token because ``type`` is ``pre_2fa``, not ``access``.
    """
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=10)
    payload: dict[str, Any] = {
        "sub": customer_id,
        "email": email,
        "role": "CUSTOMER",
        "type": "pre_2fa",
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, _settings.JWT_SECRET_KEY, algorithm=_settings.JWT_ALGORITHM)


def decode_token(token: str) -> dict[str, Any]:
    """Decode and verify a JWT token.

    Returns the payload dict.
    Raises ExpiredSignatureError if the token has expired.
    Raises InvalidTokenError if the token is invalid.
    """
    return jwt.decode(
        token,
        _settings.JWT_SECRET_KEY,
        algorithms=[_settings.JWT_ALGORITHM],
    )


# ── Secure Random Tokens ──────────────────────────────────────


def generate_secure_token(length: int = 32) -> str:
    """Generate a cryptographically secure URL-safe token."""
    return secrets.token_urlsafe(length)


def token_expiry(hours: int | None = None) -> datetime:
    """Return an expiry datetime for a token (default: configured hours)."""
    h = hours if hours is not None else _settings.CUSTOMER_TOKEN_EXPIRE_HOURS
    return datetime.now(timezone.utc) + timedelta(hours=h)

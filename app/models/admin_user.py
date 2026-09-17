"""Admin User model for the AVS AI Shield Admin Portal.

Replaces the single env-configured admin credential with real
database-backed admin accounts that have roles and per-user
passwords.

Roles:
- ``admin``   — full access: all pages, all mutations, user management.
- ``support`` — read-only everywhere plus a limited set of support
                actions (customer notes, password resets, device
                rename/disable/enable, license device resets).
- ``viewer``  — read-only access to every admin page and API.

The first admin account is seeded automatically from the
``ADMIN_USERNAME`` / ``ADMIN_PASSWORD`` env vars on first login.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class AdminRole(str, enum.Enum):
    """Admin portal access levels."""

    ADMIN = "admin"
    SUPPORT = "support"
    VIEWER = "viewer"


class AdminUser(Base):
    """An admin portal user with role-based access."""

    __tablename__ = "admin_users"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    username: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=AdminRole.VIEWER.value,
        server_default=text("'viewer'"),
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    # ── Two-factor authentication (TOTP / RFC 6238) ──────────
    totp_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    last_login: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

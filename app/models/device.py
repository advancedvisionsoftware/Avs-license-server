"""Device model for the AVS License Server.

A Device is bound to an EntitlementLicense (Professional customers only).
FREE customers do not have device records — they authenticate by email+password.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class Device(Base):
    """Represents a physical device bound to an entitlement license."""

    __tablename__ = "devices"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4
    )
    license_id: Mapped[int] = mapped_column(
        ForeignKey("entitlement_licenses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_fingerprint: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )
    device_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    windows_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    app_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_seen: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="active", server_default=text("'active'"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # ── Relationships ────────────────────────────────────────
    license: Mapped["EntitlementLicense"] = relationship("EntitlementLicense", back_populates="devices")
    audit_logs: Mapped[list["AuditLog"]] = relationship(
        "AuditLog", back_populates="device", foreign_keys="AuditLog.device_id"
    )

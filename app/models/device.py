"""Device model for the AVS License Server.

A Device can be bound to either a CustomerAccount (for all customers,
including FREE) or an EntitlementLicense (for PROFESSIONAL customers
who activated via the SDK).

When ``license_id`` is NULL, the device is tracked as an installation
for a FREE customer. When the customer upgrades to PROFESSIONAL and
activates a license, the device record is linked to the license.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class Device(Base):
    """Represents a physical device associated with a customer account."""

    __tablename__ = "devices"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4
    )
    customer_id: Mapped[str | None] = mapped_column(
        ForeignKey("customer_accounts.id", ondelete="CASCADE"), nullable=True, index=True
    )
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("entitlement_licenses.id", ondelete="CASCADE"), nullable=True, index=True
    )
    device_fingerprint: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )
    mac_address: Mapped[str | None] = mapped_column(
        String(17), nullable=True, index=True
    )
    device_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    windows_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    app_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Edition installed on this device: FREE or PROFESSIONAL
    edition: Mapped[str] = mapped_column(
        String(20), nullable=False, default="FREE", server_default=text("'FREE'")
    )
    activated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    installed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    uninstalled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_seen: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # ── Anti-piracy signals ──────────────────────────────────
    activation_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    last_seen_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="active", server_default=text("'active'"), index=True
    )
    # Secret token the uninstaller uses to mark this device uninstalled
    # without needing the customer's auth session.
    uninstall_token: Mapped[str | None] = mapped_column(
        String(64), nullable=True, unique=True, index=True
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

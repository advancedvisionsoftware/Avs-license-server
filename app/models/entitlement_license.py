"""EntitlementLicense model for the AVS License Server.

A License is issued from an ACTIVE CustomerEntitlement.  It represents the
cryptographic proof that a customer is authorised to use a specific product
at a specific edition.

    Customer → Entitlement → License → Device (future)

This table is separate from the legacy ``licenses`` table which is tied to
the old admin-portal User/LicensePlan system.  ``entitlement_licenses`` is
the new entitlement-based license issuance layer.
"""

from __future__ import annotations

import enum
import uuid as _uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class LicenseStatus(str, enum.Enum):
    """Lifecycle status of an issued license."""
    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"
    SUSPENDED = "SUSPENDED"


class LicenseIssuanceType(str, enum.Enum):
    """How a license was created — for reporting, auditing, and automation."""
    AUTOMATIC_PURCHASE = "AUTOMATIC_PURCHASE"
    MANUAL_ADMIN = "MANUAL_ADMIN"
    RESELLER = "RESELLER"
    PROMOTIONAL = "PROMOTIONAL"
    TRIAL = "TRIAL"
    SUPPORT = "SUPPORT"
    ENTERPRISE = "ENTERPRISE"


class EntitlementLicense(Base):
    """A cryptographically signed software license issued from an entitlement.

    Fields:
        id: Auto-increment primary key.
        uuid: Globally unique identifier (UUID v4).
        license_key: Human-readable key in AVS-XXXX-XXXX-XXXX-XXXX format.
        customer_id: FK to customer_accounts.id.
        entitlement_id: FK to customer_entitlements.id.
        product_id: FK to products.id.
        edition: Product edition (FREE, PROFESSIONAL, etc.).
        status: LicenseStatus enum value.
        activation_type: How the license was activated (LIFETIME, SUBSCRIPTION).
        issued_at: When the license was issued.
        expires_at: When the license expires (None for lifetime).
        last_refreshed_at: Last time the license was refreshed/reissued.
        signature: Cryptographic signature proving license authenticity.
        public_metadata: JSON dict of public metadata (visible to client).
        private_metadata: JSON dict of private metadata (server-only).
        created_at: Record creation timestamp.
        updated_at: Record update timestamp.
    """

    __tablename__ = "entitlement_licenses"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    uuid: Mapped[str] = mapped_column(
        String(36), unique=True, nullable=False,
        default=lambda: str(_uuid.uuid4()), index=True,
    )
    license_key: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True,
    )
    customer_id: Mapped[str] = mapped_column(
        ForeignKey("customer_accounts.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    entitlement_id: Mapped[int] = mapped_column(
        ForeignKey("customer_entitlements.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    edition: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=LicenseStatus.ACTIVE.value,
        server_default="'ACTIVE'", index=True,
    )
    activation_type: Mapped[str] = mapped_column(String(20), nullable=False)
    issuance_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default=LicenseIssuanceType.MANUAL_ADMIN.value,
        server_default="'MANUAL_ADMIN'", index=True,
    )
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True,
    )
    last_refreshed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    signature: Mapped[str] = mapped_column(Text, nullable=False)
    public_metadata: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    private_metadata: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(),
        nullable=False,
    )

    # ── Relationships ────────────────────────────────────────
    customer: Mapped["CustomerAccount"] = relationship(
        "CustomerAccount", lazy="joined",
    )
    entitlement: Mapped["CustomerEntitlement"] = relationship(
        "CustomerEntitlement", lazy="joined",
    )
    product: Mapped["Product"] = relationship("Product", lazy="joined")
    devices: Mapped[list["Device"]] = relationship(
        "Device", back_populates="license", cascade="all, delete-orphan"
    )
    audit_logs: Mapped[list["AuditLog"]] = relationship(
        "AuditLog", back_populates="license", foreign_keys="AuditLog.license_id"
    )

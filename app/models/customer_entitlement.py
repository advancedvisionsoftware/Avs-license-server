"""Customer Entitlement model for the AVS License Server.

A Customer does not directly own a License. A Customer owns an Entitlement.
An Entitlement may later generate one or more Licenses.

    Customer → Entitlement → License → Device

This architecture supports free and professional editions, subscriptions,
promotional access, and product bundles without redesign.
"""

from __future__ import annotations

import enum
import uuid as _uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class Edition(str, enum.Enum):
    """Product edition tier."""

    FREE = "FREE"
    PROFESSIONAL = "PROFESSIONAL"


class EntitlementStatus(str, enum.Enum):
    """Lifecycle status of an entitlement."""

    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    PENDING = "PENDING"
    SUSPENDED = "SUSPENDED"


class EntitlementSource(str, enum.Enum):
    """How the entitlement was acquired."""

    AUTO_FREE = "AUTO_FREE"
    PURCHASE = "PURCHASE"
    PROMOTION = "PROMOTION"
    ADMIN = "ADMIN"
    BUNDLE = "BUNDLE"
    RESELLER = "RESELLER"


class ActivationType(str, enum.Enum):
    """How the entitlement is activated/refreshed."""

    LIFETIME = "LIFETIME"
    SUBSCRIPTION = "SUBSCRIPTION"


class CustomerEntitlement(Base):
    """A customer's entitlement to a product at a specific edition.

    This sits between the Customer and License layers. One entitlement
    can later spawn multiple licenses (e.g. multi-device). The entitlement
    tracks the *right to use* a product; the license tracks the *actual usage*.
    """

    __tablename__ = "customer_entitlements"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    uuid: Mapped[str] = mapped_column(
        String(36), unique=True, nullable=False, default=lambda: str(_uuid.uuid4()), index=True
    )
    customer_id: Mapped[str] = mapped_column(
        ForeignKey("customer_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    edition: Mapped[str] = mapped_column(
        String(30), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EntitlementStatus.ACTIVE.value,
        server_default=text("'ACTIVE'"), index=True
    )
    source: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EntitlementSource.AUTO_FREE.value,
        server_default=text("'AUTO_FREE'")
    )
    activation_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ActivationType.LIFETIME.value,
        server_default=text("'LIFETIME'")
    )
    valid_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    valid_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    auto_renew: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Number of devices (seats) this entitlement covers — set from the
    # Stripe checkout quantity for multi-license purchases (1/2/3/5 PCs).
    seat_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    subscription_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    order_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # ── Relationships ────────────────────────────────────────
    product: Mapped["Product"] = relationship("Product", lazy="joined")

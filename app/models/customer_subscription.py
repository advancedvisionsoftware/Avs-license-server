"""Customer Subscription model for the AVS AI Shield platform.

The subscription is the single source of truth for what a customer can access.
Every customer has exactly one ACTIVE subscription at any time.

    CustomerAccount → CustomerSubscription (1:many, but only one ACTIVE at a time)
    CustomerAccount → CustomerEntitlement → EntitlementLicense (PRO only)

FREE customers have a subscription but no entitlement or license.
PROFESSIONAL customers have a subscription + entitlement + license.
"""

from __future__ import annotations

import enum
import uuid as _uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class SubscriptionPlan(str, enum.Enum):
    """Available subscription tiers."""
    FREE = "FREE"
    PROFESSIONAL = "PROFESSIONAL"


class SubscriptionStatus(str, enum.Enum):
    """Lifecycle status of a subscription."""
    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    UPGRADED = "UPGRADED"


class CustomerSubscription(Base):
    """A customer's subscription — the source of truth for feature access.

    Only one subscription should be ACTIVE per customer at any time.
    When a customer upgrades from FREE to PROFESSIONAL, the FREE subscription
    is marked UPGRADED and a new PROFESSIONAL subscription is created.
    """

    __tablename__ = "customer_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    uuid: Mapped[str] = mapped_column(
        String(36), unique=True, nullable=False,
        default=lambda: str(_uuid.uuid4()), index=True,
    )
    customer_id: Mapped[str] = mapped_column(
        ForeignKey("customer_accounts.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    plan: Mapped[str] = mapped_column(
        String(30), nullable=False, index=True,
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=SubscriptionStatus.ACTIVE.value,
        server_default=text("'ACTIVE'"), index=True,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    # Dunning state — set to "PAST_DUE" by the invoice.payment_failed
    # webhook while Stripe retries the charge. Kept separate from
    # ``status`` so the customer keeps Professional access during the
    # retry window; cleared on the next successful payment.
    payment_status: Mapped[str | None] = mapped_column(
        String(20), nullable=True,
    )
    upgrade_reason: Mapped[str | None] = mapped_column(
        String(255), nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
        onupdate=func.now(), nullable=False,
    )

    # ── Relationships ────────────────────────────────────────
    customer: Mapped["CustomerAccount"] = relationship(
        "CustomerAccount", back_populates="subscriptions",
    )

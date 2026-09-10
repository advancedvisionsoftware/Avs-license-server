"""Order model for the AVS AI Shield platform.

An Order represents a commercial transaction linked to a customer, product,
subscription, and optionally a license. Orders are the financial audit trail
that connects purchases to the licensing system.

    CustomerAccount → Order → Product
                       ↓        ↓
              Subscription   License

Orders can be created automatically (from automated purchase flows) or
manually by admins (manual orders, manual upgrades).
"""

from __future__ import annotations

import enum
import uuid as _uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class OrderStatus(str, enum.Enum):
    """Lifecycle status of an order."""
    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    REFUNDED = "REFUNDED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


class PaymentProvider(str, enum.Enum):
    """Supported payment providers."""
    MANUAL = "MANUAL"
    STRIPE = "STRIPE"
    PAYPAL = "PAYPAL"
    RAZORPAY = "RAZORPAY"
    PADDLE = "PADDLE"


class Order(Base):
    """A commercial order linked to a customer, product, and subscription.

    Fields:
        id: Auto-increment primary key.
        uuid: Globally unique identifier (UUID v4).
        customer_id: FK to customer_accounts.id.
        product_id: FK to products.id.
        subscription_id: FK to customer_subscriptions.id (nullable).
        license_id: FK to entitlement_licenses.id (nullable).
        amount: Order amount in the given currency.
        currency: ISO 4217 currency code (e.g. USD, EUR, INR).
        payment_provider: PaymentProvider enum value.
        transaction_id: External transaction ID from the payment provider.
        status: OrderStatus enum value.
        purchase_date: When the purchase was made.
        renewal_date: When the subscription renews (nullable).
        invoice_number: Human-readable invoice number.
        invoice_url: URL to download/view the invoice (nullable).
        notes: Admin notes about this order.
        license_generated: Whether a license was generated from this order.
        subscription_created: Whether a subscription was created from this order.
        created_at: Record creation timestamp.
        updated_at: Record update timestamp.
    """

    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    uuid: Mapped[str] = mapped_column(
        String(36), unique=True, nullable=False,
        default=lambda: str(_uuid.uuid4()), index=True,
    )
    customer_id: Mapped[str] = mapped_column(
        ForeignKey("customer_accounts.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    subscription_id: Mapped[int | None] = mapped_column(
        ForeignKey("customer_subscriptions.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("entitlement_licenses.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )

    amount: Mapped[float] = mapped_column(
        Numeric(10, 2), nullable=False, default=0.0,
        server_default=text("0"),
    )
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="USD", server_default=text("'USD'"),
    )
    payment_provider: Mapped[str] = mapped_column(
        String(20), nullable=False, default=PaymentProvider.MANUAL.value,
        server_default=text("'MANUAL'"),
    )
    transaction_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True, index=True,
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=OrderStatus.PENDING.value,
        server_default=text("'PENDING'"), index=True,
    )
    purchase_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    renewal_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    invoice_number: Mapped[str | None] = mapped_column(
        String(100), nullable=True, index=True,
    )
    invoice_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    license_generated: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false"),
    )
    subscription_created: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
        onupdate=func.now(), nullable=False,
    )

    # ── Relationships ────────────────────────────────────────
    customer: Mapped["CustomerAccount"] = relationship("CustomerAccount", lazy="joined")
    product: Mapped["Product"] = relationship("Product", lazy="joined")
    subscription: Mapped["CustomerSubscription | None"] = relationship(
        "CustomerSubscription", lazy="joined",
    )
    license: Mapped["EntitlementLicense | None"] = relationship(
        "EntitlementLicense", lazy="joined",
    )

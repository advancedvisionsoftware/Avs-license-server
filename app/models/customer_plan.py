"""Customer Plan model for the AVS Shield platform.

Tracks the customer's current plan assignment (FREE, PROFESSIONAL, etc.).
This is separate from the CustomerAccount to allow future plans (Business,
Lifetime, Beta, Trial) without redesigning the database.

    CustomerAccount → CustomerPlan (1:many, but only one ACTIVE at a time)
    CustomerAccount → CustomerEntitlement → EntitlementLicense (PRO only)

FREE customers have a CustomerPlan but no entitlement or license.
PROFESSIONAL customers have a CustomerPlan + entitlement + license.
"""

from __future__ import annotations

import enum
import uuid as _uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class PlanType(str, enum.Enum):
    """Available plan tiers."""
    FREE = "FREE"
    PROFESSIONAL = "PROFESSIONAL"


class PlanStatus(str, enum.Enum):
    """Lifecycle status of a plan assignment."""
    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    UPGRADED = "UPGRADED"


class CustomerPlan(Base):
    """A customer's plan assignment.

    Only one plan should be ACTIVE per customer at any time.
    When a customer upgrades from FREE to PROFESSIONAL, the FREE plan
    is marked UPGRADED and a new PROFESSIONAL plan is created.
    """

    __tablename__ = "customer_plans"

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
        String(20), nullable=False, default=PlanStatus.ACTIVE.value,
        server_default=text("'ACTIVE'"), index=True,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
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
        "CustomerAccount", back_populates="plans",
    )

"""License plan model for the AVS License Server."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class LicensePlan(Base):
    """Represents a licensing tier (Free, Trial, Monthly, Annual, Lifetime)."""

    __tablename__ = "license_plans"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    edition: Mapped[str | None] = mapped_column(
        String(50), nullable=True, index=True,
        comment="Product edition e.g. Standard, Pro, Enterprise"
    )
    duration_days: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="Null or 0 means lifetime (no expiry)"
    )
    max_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    product_id: Mapped[int | None] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # ── Relationships ────────────────────────────────────────
    licenses: Mapped[list["License"]] = relationship(
        "License", back_populates="plan"
    )
    product: Mapped["Product | None"] = relationship("Product", back_populates="plans")

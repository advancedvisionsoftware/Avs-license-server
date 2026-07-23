"""Product model for the AVS License Server."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class Product(Base):
    """Represents a product (e.g. AVS PC Optimizer) that owns plans and licenses."""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    internal_code: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    minimum_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    latest_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    force_upgrade_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    website: Mapped[str | None] = mapped_column(String(500), nullable=True)
    support_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    icon: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", server_default=text("'active'"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # ── Relationships ────────────────────────────────────────
    plans: Mapped[list["LicensePlan"]] = relationship(
        "LicensePlan", back_populates="product"
    )
    licenses: Mapped[list["License"]] = relationship(
        "License", back_populates="product"
    )
    releases: Mapped[list["Release"]] = relationship(
        "Release", back_populates="product", cascade="all, delete-orphan"
    )

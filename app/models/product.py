"""Product model for the AVS License Server.

The Product entity is the single source of truth for every AVS Shield product.
Every future module (Licenses, Downloads, Orders, Subscriptions, Devices) must
reference Products instead of hardcoded product names.
"""

from __future__ import annotations

import uuid as _uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class Product(Base):
    """Represents a product (e.g. AVS Shield Optimizer) that owns plans, licenses, and downloads."""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    uuid: Mapped[str] = mapped_column(
        String(36), unique=True, nullable=False, default=lambda: str(_uuid.uuid4()), index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    internal_code: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )
    short_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    product_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    edition: Mapped[str | None] = mapped_column(String(50), nullable=True)
    current_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    minimum_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    latest_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    force_upgrade_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    platform: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    download_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    website: Mapped[str | None] = mapped_column(String(500), nullable=True)
    support_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    icon: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", server_default=text("'active'"), index=True
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    is_free: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    supports_trial: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    supports_subscription: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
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
    downloads: Mapped[list["ProductDownload"]] = relationship(
        "ProductDownload", back_populates="product", cascade="all, delete-orphan"
    )


class ProductDownload(Base):
    """Represents a downloadable file for a product on a specific platform."""

    __tablename__ = "product_downloads"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    platform: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    download_url: Mapped[str] = mapped_column(String(500), nullable=False)
    file_size: Mapped[str | None] = mapped_column(String(50), nullable=True)
    version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    checksum: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # ── Relationships ────────────────────────────────────────
    product: Mapped["Product"] = relationship(
        "Product", back_populates="downloads"
    )

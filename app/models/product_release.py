"""ProductRelease model for the AVS License Server.

Each Product can have multiple ProductReleases distributed through update
channels and targeting specific platforms.  This table is the single source
of truth for the Product Manifest API used by desktop update checks, website
download pages, and the future auto-updater.
"""

from __future__ import annotations

import enum
import uuid as _uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class ReleaseChannel(str, enum.Enum):
    """Release distribution channel."""
    STABLE = "STABLE"
    BETA = "BETA"
    ALPHA = "ALPHA"
    INTERNAL = "INTERNAL"


class Platform(str, enum.Enum):
    """Target operating system / architecture."""
    WINDOWS_X64 = "WINDOWS_X64"
    WINDOWS_ARM64 = "WINDOWS_ARM64"
    MAC_INTEL = "MAC_INTEL"
    MAC_ARM = "MAC_ARM"
    LINUX = "LINUX"


class ProductRelease(Base):
    """Represents a published release for a Product."""

    __tablename__ = "product_releases"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    uuid: Mapped[str] = mapped_column(
        String(36), unique=True, nullable=False,
        default=lambda: str(_uuid.uuid4()), index=True,
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    version: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    release_channel: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ReleaseChannel.STABLE.value,
        index=True,
        comment="STABLE, BETA, ALPHA, INTERNAL",
    )
    platform: Mapped[str] = mapped_column(
        String(20), nullable=False, default=Platform.WINDOWS_X64.value,
        index=True,
        comment="WINDOWS_X64, WINDOWS_ARM64, MAC_INTEL, MAC_ARM, LINUX",
    )
    release_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    download_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    sha256_checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)
    file_size: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="File size in bytes",
    )
    minimum_supported_version: Mapped[str | None] = mapped_column(
        String(50), nullable=True,
        comment="Minimum client version that can upgrade to this release",
    )
    force_update: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false",
        comment="If true, clients must update to this version",
    )
    published: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false",
        index=True,
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(),
        nullable=False,
    )

    # ── Relationships ────────────────────────────────────────
    product: Mapped["Product"] = relationship("Product", backref="product_releases")

"""Release model for the AVS License Server.

Each Product can have multiple Releases distributed through update channels.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class Release(Base):
    """Represents a software release for a Product."""

    __tablename__ = "releases"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    build_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    channel: Mapped[str] = mapped_column(
        String(20), nullable=False, default="stable", server_default=text("'stable'"), index=True,
        comment="stable, beta, preview, internal"
    )
    release_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    minimum_supported_version: Mapped[str | None] = mapped_column(
        String(50), nullable=True,
        comment="Minimum version that can upgrade to this release"
    )
    force_upgrade: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false"),
        comment="If true, clients must upgrade to this version"
    )
    critical_update: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false"),
        comment="If true, marks this as a critical/security update"
    )
    download_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    sha256_checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)
    installer_size: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="Size in bytes"
    )
    release_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    windows_version_support: Mapped[str | None] = mapped_column(
        String(200), nullable=True,
        comment="e.g. Windows 10+, Windows 11"
    )
    architecture: Mapped[str] = mapped_column(
        String(10), nullable=False, default="x64", server_default=text("'x64'"),
        comment="x64, arm64, both"
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="draft", server_default=text("'draft'"), index=True,
        comment="draft, published, deprecated, archived"
    )
    download_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    unique_download_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    bandwidth_used: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0"),
        comment="Total bytes transferred"
    )
    rollback_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    is_rolled_back: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false"),
        comment="If true, this release has been rolled back"
    )
    storage_backend: Mapped[str | None] = mapped_column(
        String(20), nullable=True,
        comment="local, s3, r2, azure, gcs"
    )
    storage_path: Mapped[str | None] = mapped_column(
        String(500), nullable=True,
        comment="Path/key in the storage backend"
    )
    signature_fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True,
        comment="Digital signature fingerprint for verification"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # ── Relationships ────────────────────────────────────────
    product: Mapped["Product"] = relationship("Product", back_populates="releases")
    downloads: Mapped[list["ReleaseDownload"]] = relationship(
        "ReleaseDownload", back_populates="release", cascade="all, delete-orphan"
    )


class ReleaseDownload(Base):
    """Tracks individual download events for analytics."""

    __tablename__ = "release_downloads"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    release_id: Mapped[int] = mapped_column(
        ForeignKey("releases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_fingerprint: Mapped[str | None] = mapped_column(
        String(255), nullable=True, index=True
    )
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(500), nullable=True)
    app_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    windows_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    architecture: Mapped[str | None] = mapped_column(String(10), nullable=True)
    download_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="completed", server_default=text("'completed'"),
        comment="started, completed, failed"
    )
    downloaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    # ── Relationships ────────────────────────────────────────
    release: Mapped["Release"] = relationship("Release", back_populates="downloads")

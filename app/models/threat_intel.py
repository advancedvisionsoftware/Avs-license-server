"""Threat-intel pipeline models for the AVS License Server.

Three tables back the signed threat-intel bundle served to AVS desktop
clients:

  * ``threat_intel_snapshots`` — last-good canonicalised indicator set per
    upstream feed, so a failed fetch never erases working data.
  * ``threat_intel_bundles`` — versioned, gzip-compressed, Ed25519-signed
    payload history; only the newest row is served to clients.
  * ``threat_intel_indicators`` — AVS-curated manual block entries merged
    into every bundle (admin-maintained, future community-report target).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, LargeBinary, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class ThreatIntelSnapshot(Base):
    """Last successful fetch per upstream feed source."""

    __tablename__ = "threat_intel_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True,
    )
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
    )
    url_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    host_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Gzipped JSON {"urls": [...], "hosts": [...]} — canonicalised.
    payload_gz: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    last_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(),
        nullable=False,
    )


class ThreatIntelBundle(Base):
    """A built, signed threat-intel bundle. Newest version wins."""

    __tablename__ = "threat_intel_bundles"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    version: Mapped[int] = mapped_column(
        Integer, unique=True, nullable=False, index=True,
    )
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
    )
    # gzip of the canonical JSON bundle (the signed bytes are pre-compression).
    payload_gz: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    signature_hex: Mapped[str] = mapped_column(String(128), nullable=False)
    url_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    host_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_stats: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )


class ThreatIntelIndicator(Base):
    """Manually-curated AVS indicator merged into every bundle."""

    __tablename__ = "threat_intel_indicators"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(
        String(8), nullable=False, index=True, comment="'url' or 'host'",
    )
    value: Mapped[str] = mapped_column(String(2048), nullable=False, index=True)
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, default="manual",
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true",
    )
    created_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )

"""Customer Configuration model for the AVS License Server.

A CustomerConfiguration stores a versioned, aggregated configuration blob
for a customer. The desktop application fetches this single object instead
of calling multiple feature-specific APIs.

Fields:
    id: UUID primary key.
    customer_id: FK to customer_accounts.id (unique — one config per customer).
    version: Monotonically increasing version number.
    config: JSON blob containing the full aggregated configuration.
    checksum: SHA-256 hash of the config JSON for efficient change detection.
    created_at: Record creation timestamp.
    updated_at: Record update timestamp.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.database.connection import Base


class CustomerConfiguration(Base):
    """Versioned configuration snapshot for a customer.

    The desktop app requests GET /api/customer/configuration and receives
    this object. It compares the version/checksum with its local cache to
    determine whether it needs to apply updates.
    """

    __tablename__ = "customer_configurations"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    customer_id: Mapped[str] = mapped_column(
        ForeignKey("customer_accounts.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1"),
    )
    config: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    checksum: Mapped[str | None] = mapped_column(
        String(64), nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    # ── Relationships ────────────────────────────────────────
    customer: Mapped["CustomerAccount"] = relationship(
        "CustomerAccount", backref="configuration",
    )

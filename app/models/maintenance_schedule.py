"""Maintenance Schedule model for the AVS License Server.

A MaintenanceSchedule represents a customer's configured cleaning schedule.
Tasks are stored as a JSON array to allow future task types without schema changes.

Fields:
    id: UUID primary key.
    customer_id: FK to customer_accounts.id (owner).
    device_id: Optional FK to devices.id (target device, nullable for all devices).
    name: User-friendly schedule name.
    enabled: Whether the schedule is active.
    frequency: 'daily' | 'weekly' | 'monthly' | 'custom'.
    timezone: IANA timezone identifier (e.g. 'America/New_York').
    schedule_time: Time of day in HH:mm format (24-hour).
    day_of_week: For weekly schedules (0=Sun, 6=Sat).
    day_of_month: For monthly schedules (1-31).
    custom_interval_hours: For custom schedules (interval in hours).
    tasks: JSON array of task identifiers (future-proof, no schema change for new tasks).
    created_at: Record creation timestamp.
    updated_at: Record update timestamp.
    last_run_at: Last execution timestamp (null until Phase 2).
    next_run_at: Next scheduled execution (null until Phase 2).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Uuid, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.database.connection import Base


class MaintenanceSchedule(Base):
    """Represents a customer's maintenance cleaning schedule."""

    __tablename__ = "maintenance_schedules"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    customer_id: Mapped[str] = mapped_column(
        ForeignKey("customer_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    device_id: Mapped[str | None] = mapped_column(
        Uuid,
        ForeignKey("devices.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true"),
    )
    frequency: Mapped[str] = mapped_column(
        String(20), nullable=False, index=True,
    )
    timezone: Mapped[str] = mapped_column(
        String(50), nullable=False, default="UTC", server_default=text("'UTC'"),
    )
    schedule_time: Mapped[str] = mapped_column(
        String(5), nullable=False, default="03:00", server_default=text("'03:00'"),
    )
    day_of_week: Mapped[int | None] = mapped_column(Integer, nullable=True)
    day_of_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    custom_interval_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tasks: Mapped[list] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
        server_default=text("'[]'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )
    last_run_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    next_run_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True,
    )

    # ── Relationships ────────────────────────────────────────
    customer: Mapped["CustomerAccount"] = relationship(
        "CustomerAccount", backref="maintenance_schedules",
    )
    device: Mapped["Device | None"] = relationship(
        "Device", foreign_keys=[device_id],
    )

"""Notification campaign models for the AVS License Server.

Two tables:

``notifications``
    Admin-created campaigns. ``target_plan`` segments the audience
    (FREE / PROFESSIONAL / ALL). ``recurrence_days`` makes a campaign
    repeat — e.g. 7 means each device becomes eligible again one week
    after its last delivery (weekly upgrade reminder).

``device_notification_deliveries``
    One row per (device, notification) hand-off. ``delivered_at`` is
    set when the notification is included in a sync response;
    ``acked_at``/``action`` are filled when the app confirms it was
    shown / clicked / dismissed.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class NotificationTarget:
    FREE = "FREE"
    PROFESSIONAL = "PROFESSIONAL"
    ALL = "ALL"


class Notification(Base):
    """An admin-authored message pushed to desktop apps via sync."""

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    # e.g. "upgrade_reminder", "broadcast", "info"
    kind: Mapped[str] = mapped_column(String(50), nullable=False, default="broadcast")
    # FREE | PROFESSIONAL | ALL
    target_plan: Mapped[str] = mapped_column(
        String(20), nullable=False, default=NotificationTarget.ALL
    )
    # NULL = one-shot; N = device eligible again N days after last delivery
    recurrence_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Optional deep-link / external URL the app may open on click
    action_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    active: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    deliveries: Mapped[list["DeviceNotificationDelivery"]] = relationship(
        "DeviceNotificationDelivery", back_populates="notification",
        cascade="all, delete-orphan",
    )


class DeviceNotificationDelivery(Base):
    """Tracks that a notification was handed to a specific device."""

    __tablename__ = "device_notification_deliveries"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    notification_id: Mapped[int] = mapped_column(
        ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    delivered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Set when the app POSTs an ack — action is shown|clicked|dismissed
    acked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    action: Mapped[str | None] = mapped_column(String(20), nullable=True)

    notification: Mapped["Notification"] = relationship(
        "Notification", back_populates="deliveries"
    )

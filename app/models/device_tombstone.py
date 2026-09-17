"""Device tombstone model for the AVS License Server.

When an admin hard-removes a device, a tombstone row is written here so
the fingerprint cannot silently re-register — the removal actually
sticks. Without this, a removed device would reappear on the next
desktop sync, defeating remote sign-out.

Tombstones are keyed by fingerprint globally (not per-customer): a
fingerprint that was removed for abuse stays blocked even if it tries
to re-register under a different account. An admin can clear a
tombstone to allow re-registration (e.g. second-hand hardware).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class DeviceTombstone(Base):
    """A fingerprint that was admin-removed and must not re-register."""

    __tablename__ = "device_tombstones"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4
    )
    device_fingerprint: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )
    # Customer who owned the device at removal time (informational —
    # the block applies to the fingerprint regardless of account).
    customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

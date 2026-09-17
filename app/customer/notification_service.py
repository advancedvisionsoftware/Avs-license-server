"""Device notification service — centralized push-to-desktop messaging.

Admins create ``Notification`` campaigns targeted at a plan segment
(FREE / PROFESSIONAL / ALL). The desktop app picks them up through the
sync endpoint and shows them as system-tray popups.

Delivery model
--------------
A notification is *pending* for a device when:

- it is ``active`` and not expired,
- ``target_plan`` matches the device's plan (or is ``ALL``), and
- for one-shot campaigns: the device has never received it;
- for recurring campaigns (``recurrence_days=N``): the device's last
  delivery is older than N days.

When a sync response includes a notification we immediately write a
``DeviceNotificationDelivery`` row — that is what enforces the
once-per-week cadence for recurring campaigns and prevents one-shot
campaigns from being re-sent. The app later POSTs an ack
(shown/clicked/dismissed) which fills ``acked_at``/``action`` for
analytics.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.notification import (
    DeviceNotificationDelivery,
    Notification,
    NotificationTarget,
)

log = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(dt_timezone.utc)


def get_pending_notifications(
    db: Session,
    device: Device,
    plan: str,
) -> list[Notification]:
    """Return active notifications this device should see now.

    Args:
        device: The registered device making the sync call.
        plan:   The customer's current plan ("FREE" / "PROFESSIONAL").
    """
    now = _utcnow()

    stmt = (
        select(Notification)
        .where(Notification.active.is_(True))
        .where(
            (Notification.target_plan == NotificationTarget.ALL)
            | (Notification.target_plan == plan)
        )
        .where(
            (Notification.expires_at.is_(None))
            | (Notification.expires_at > now)
        )
    )
    candidates = db.execute(stmt).scalars().all()
    if not candidates:
        return []

    # One query: latest delivery per notification for this device
    latest_deliveries = dict(
        db.execute(
            select(
                DeviceNotificationDelivery.notification_id,
                func.max(DeviceNotificationDelivery.delivered_at),
            )
            .where(DeviceNotificationDelivery.device_id == device.id)
            .where(
                DeviceNotificationDelivery.notification_id.in_(
                    [n.id for n in candidates]
                )
            )
            .group_by(DeviceNotificationDelivery.notification_id)
        ).all()
    )

    pending: list[Notification] = []
    for n in candidates:
        last = latest_deliveries.get(n.id)
        if last is None:
            pending.append(n)  # never delivered
            continue
        if n.recurrence_days is None:
            continue  # one-shot already delivered
        if last.tzinfo is None:
            last = last.replace(tzinfo=dt_timezone.utc)
        if now - last >= timedelta(days=n.recurrence_days):
            pending.append(n)  # recurrence window elapsed

    return pending


def record_deliveries(
    db: Session,
    device: Device,
    notifications: list[Notification],
) -> None:
    """Write delivery rows for notifications handed to the device."""
    for n in notifications:
        db.add(
            DeviceNotificationDelivery(
                notification_id=n.id,
                device_id=device.id,
            )
        )
    if notifications:
        db.flush()
        log.info(
            "Delivered %d notification(s) to device %s",
            len(notifications), device.id,
        )


def ack_notification(
    db: Session,
    device: Device,
    notification_id: int,
    action: str,
) -> bool:
    """Mark the most recent delivery as acknowledged by the app.

    Returns True if a matching delivery row was found.
    """
    delivery = db.execute(
        select(DeviceNotificationDelivery)
        .where(
            DeviceNotificationDelivery.device_id == device.id,
            DeviceNotificationDelivery.notification_id == notification_id,
        )
        .order_by(DeviceNotificationDelivery.delivered_at.desc())
        .limit(1)
    ).scalar_one_or_none()

    if delivery is None:
        return False

    delivery.acked_at = _utcnow()
    delivery.action = action
    db.flush()
    return True


def notification_to_dict(n: Notification) -> dict[str, Any]:
    """Serialize a notification for the sync response."""
    return {
        "id": n.id,
        "title": n.title,
        "body": n.body,
        "kind": n.kind,
        "action_url": n.action_url,
    }

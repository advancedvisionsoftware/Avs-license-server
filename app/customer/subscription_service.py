"""Customer Subscription service layer.

Business logic for creating, retrieving, and managing customer subscriptions.

The subscription is the single source of truth for feature access.
FREE customers get a subscription but no entitlement or license.
PROFESSIONAL customers get a subscription + entitlement + license (via upgrade).
"""

from __future__ import annotations

import logging
from datetime import datetime
from datetime import timezone as dt_timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.customer_subscription import (
    CustomerSubscription,
    SubscriptionPlan,
    SubscriptionStatus,
)

log = logging.getLogger("avs_license_server.subscription")


def get_active_subscription(db: Session, customer_id: str) -> CustomerSubscription | None:
    """Return the customer's currently ACTIVE subscription, or None."""
    return db.execute(
        select(CustomerSubscription).where(
            CustomerSubscription.customer_id == customer_id,
            CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()


def get_subscription_summary(db: Session, customer_id: str) -> dict[str, Any]:
    """Return a subscription summary dict for the customer."""
    sub = get_active_subscription(db, customer_id)
    if sub is None:
        return {
            "plan": SubscriptionPlan.FREE.value,
            "status": "ACTIVE",
            "started_at": None,
            "expires_at": None,
        }
    return {
        "plan": sub.plan,
        "status": sub.status,
        "started_at": _iso(sub.started_at) if sub.started_at else None,
        "expires_at": _iso(sub.expires_at) if sub.expires_at else None,
    }


def assign_free_subscription(db: Session, customer_id: str) -> CustomerSubscription:
    """Assign a FREE subscription to a new customer.

    This is called during registration. It does NOT create an entitlement
    or license — FREE customers authenticate with their account only.
    """
    existing = get_active_subscription(db, customer_id)
    if existing is not None:
        return existing

    sub = CustomerSubscription(
        customer_id=customer_id,
        plan=SubscriptionPlan.FREE.value,
        status=SubscriptionStatus.ACTIVE.value,
    )
    db.add(sub)
    db.flush()
    log.info("FREE subscription assigned: customer=%s", customer_id)
    return sub


def upgrade_to_professional(
    db: Session,
    customer_id: str,
    *,
    reason: str = "upgrade",
    expires_at: datetime | None = None,
) -> CustomerSubscription:
    """Upgrade a customer from FREE to PROFESSIONAL.

    Marks the existing FREE subscription as UPGRADED and creates a new
    PROFESSIONAL subscription. The caller is responsible for creating the
    entitlement + license after this call.
    """
    current = get_active_subscription(db, customer_id)
    if current is not None:
        if current.plan == SubscriptionPlan.PROFESSIONAL.value:
            return current
        current.status = SubscriptionStatus.UPGRADED.value
        current.ended_at = datetime.now(dt_timezone.utc)
        current.upgrade_reason = reason
        db.flush()

    new_sub = CustomerSubscription(
        customer_id=customer_id,
        plan=SubscriptionPlan.PROFESSIONAL.value,
        status=SubscriptionStatus.ACTIVE.value,
        expires_at=expires_at,
    )
    db.add(new_sub)
    db.flush()
    log.info("Customer upgraded to PROFESSIONAL: customer=%s, reason=%s", customer_id, reason)
    return new_sub


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=dt_timezone.utc)
    return dt.isoformat()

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

from app.models.customer_entitlement import (
    CustomerEntitlement,
    Edition,
    EntitlementStatus,
)
from app.models.entitlement_license import EntitlementLicense
from app.models.customer_subscription import (
    CustomerSubscription,
    SubscriptionPlan,
    SubscriptionStatus,
)

log = logging.getLogger("avs_license_server.subscription")


def get_active_subscription(db: Session, customer_id: str) -> CustomerSubscription | None:
    """Return the customer's currently ACTIVE subscription, or None.

    A subscription past ``expires_at`` no longer counts as active — this
    prevents PRO staying live forever when Stripe never sends a
    cancellation event (one-time payment links, missed webhooks).
    """
    sub = db.execute(
        select(CustomerSubscription).where(
            CustomerSubscription.customer_id == customer_id,
            CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()
    if (
        sub is not None
        and sub.expires_at is not None
        and sub.expires_at.replace(tzinfo=sub.expires_at.tzinfo or dt_timezone.utc)
        <= datetime.now(dt_timezone.utc)
    ):
        return None
    return sub


def downgrade_customer_to_free(
    db: Session,
    customer_id: str,
    *,
    reason: str,
    actor: str,
    metadata: dict | None = None,
) -> None:
    """Cancel the active PRO subscription/entitlement/license and reassign FREE.

    Shared by Stripe refund/dispute/cancellation handlers and admin refunds
    so every path removes paid access consistently. Flushes only — caller
    commits.
    """
    from app.models.audit_log import AuditLog
    from app.models.entitlement_license import LicenseStatus

    now = datetime.now(dt_timezone.utc)

    sub = db.execute(
        select(CustomerSubscription).where(
            CustomerSubscription.customer_id == customer_id,
            CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()
    if sub is not None and sub.plan == SubscriptionPlan.PROFESSIONAL.value:
        sub.status = SubscriptionStatus.CANCELLED.value
        sub.ended_at = now
        db.flush()

    ent = db.execute(
        select(CustomerEntitlement).where(
            CustomerEntitlement.customer_id == customer_id,
            CustomerEntitlement.status == EntitlementStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()
    if ent is not None:
        ent.status = EntitlementStatus.CANCELLED.value
        db.flush()

    lic = db.execute(
        select(EntitlementLicense).where(
            EntitlementLicense.customer_id == customer_id,
            EntitlementLicense.status == LicenseStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()
    if lic is not None:
        lic.status = LicenseStatus.REVOKED.value
        db.flush()

    assign_free_subscription(db, customer_id)
    db.add(AuditLog(
        action="customer.downgraded",
        entity_type="customer",
        entity_id=customer_id,
        description=reason,
        performed_by=actor,
        metadata_=metadata or {},
    ))


def get_subscription_summary(db: Session, customer_id: str) -> dict[str, Any]:
    """Return a subscription summary dict for the customer."""
    sub = get_active_subscription(db, customer_id)
    plan = sub.plan if sub is not None else SubscriptionPlan.FREE.value
    expires_at = sub.expires_at if sub is not None else None
    started_at = sub.started_at if sub is not None else None
    status = sub.status if sub is not None else "ACTIVE"

    # Fallback: active PROFESSIONAL entitlement or license should report PRO plan
    if plan != SubscriptionPlan.PROFESSIONAL.value:
        pro_ent = db.execute(
            select(CustomerEntitlement).where(
                CustomerEntitlement.customer_id == customer_id,
                CustomerEntitlement.edition == Edition.PROFESSIONAL.value,
                CustomerEntitlement.status == EntitlementStatus.ACTIVE.value,
            )
        ).scalar_one_or_none()
        pro_lic = None
        if pro_ent is None:
            now = datetime.now(dt_timezone.utc)
            pro_lic = db.execute(
                select(EntitlementLicense).where(
                    EntitlementLicense.customer_id == customer_id,
                    EntitlementLicense.edition == Edition.PROFESSIONAL.value,
                    EntitlementLicense.status == "ACTIVE",
                    # An expired license must not grant PRO forever.
                    (EntitlementLicense.expires_at.is_(None))
                    | (EntitlementLicense.expires_at > now),
                )
            ).scalar_one_or_none()
        if pro_ent is not None or pro_lic is not None:
            plan = SubscriptionPlan.PROFESSIONAL.value
            if status in (None, SubscriptionPlan.FREE.value):
                status = "ACTIVE"

    return {
        "plan": plan,
        "status": status,
        "payment_status": sub.payment_status if sub is not None else None,
        "started_at": _iso(started_at),
        "expires_at": _iso(expires_at),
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

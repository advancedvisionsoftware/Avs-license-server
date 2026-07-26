"""Customer Plan service layer.

Business logic for creating, retrieving, and managing customer plan assignments.

FREE customers get a plan but no entitlement or license.
PROFESSIONAL customers get a plan + entitlement + license (via upgrade).
"""

from __future__ import annotations

import logging
from datetime import datetime
from datetime import timezone as dt_timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.customer_plan import CustomerPlan, PlanStatus, PlanType

log = logging.getLogger("avs_license_server.plan")


def get_active_plan(db: Session, customer_id: str) -> CustomerPlan | None:
    """Return the customer's currently ACTIVE plan, or None."""
    return db.execute(
        select(CustomerPlan).where(
            CustomerPlan.customer_id == customer_id,
            CustomerPlan.status == PlanStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()


def get_plan_summary(db: Session, customer_id: str) -> dict[str, Any]:
    """Return a plan summary dict for the customer."""
    plan = get_active_plan(db, customer_id)
    if plan is None:
        return {
            "plan": PlanType.FREE.value,
            "status": "ACTIVE",
            "started_at": None,
        }
    return {
        "plan": plan.plan,
        "status": plan.status,
        "started_at": _iso(plan.started_at) if plan.started_at else None,
    }


def assign_free_plan(db: Session, customer_id: str) -> CustomerPlan:
    """Assign a FREE plan to a new customer.

    This is called during registration. It does NOT create an entitlement
    or license — FREE customers authenticate with their account only.
    """
    existing = get_active_plan(db, customer_id)
    if existing is not None:
        return existing

    plan = CustomerPlan(
        customer_id=customer_id,
        plan=PlanType.FREE.value,
        status=PlanStatus.ACTIVE.value,
    )
    db.add(plan)
    db.flush()
    log.info("FREE plan assigned: customer=%s", customer_id)
    return plan


def upgrade_to_professional(
    db: Session,
    customer_id: str,
    *,
    reason: str = "upgrade",
) -> CustomerPlan:
    """Upgrade a customer from FREE to PROFESSIONAL.

    Marks the existing FREE plan as UPGRADED and creates a new
    PROFESSIONAL plan. The caller is responsible for creating the
    entitlement + license after this call.
    """
    current = get_active_plan(db, customer_id)
    if current is not None:
        if current.plan == PlanType.PROFESSIONAL.value:
            return current
        current.status = PlanStatus.UPGRADED.value
        current.ended_at = datetime.now(dt_timezone.utc)
        current.upgrade_reason = reason
        db.flush()

    new_plan = CustomerPlan(
        customer_id=customer_id,
        plan=PlanType.PROFESSIONAL.value,
        status=PlanStatus.ACTIVE.value,
    )
    db.add(new_plan)
    db.flush()
    log.info("Customer upgraded to PROFESSIONAL: customer=%s, reason=%s", customer_id, reason)
    return new_plan


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=dt_timezone.utc)
    return dt.isoformat()

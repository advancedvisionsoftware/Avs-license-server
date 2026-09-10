"""Capability Service for the AVS AI Shield platform.

Answers capability questions based on the customer's subscription plan.
This is the only service that should be consulted for feature access —
no code should check subscription plan names directly.

Usage:
    service = CapabilityService(db)
    if service.can_use(customer, "smart_scheduler"):
        # enable smart scheduler feature

    available = service.list_available(customer)
    locked = service.list_locked(customer)
    upcoming = service.list_upcoming()
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config.capability_registry import (
    Capability,
    _CAPABILITY_BY_ID,
    all_active_capabilities,
    all_upcoming_capabilities,
    get_capabilities_for_plan,
)
from app.customer.capability_schemas import CapabilityInfo
from app.models.customer_account import CustomerAccount
from app.models.customer_subscription import CustomerSubscription, SubscriptionStatus

logger = logging.getLogger("avs_license_server.capability_service")


class CapabilityService:
    """Resolves feature capabilities for a customer based on their subscription."""

    def __init__(self, db: Session):
        self.db = db

    def _get_customer_plan(self, customer: CustomerAccount) -> str:
        """Return the customer's active subscription plan, defaulting to FREE."""
        sub = self.db.execute(
            select(CustomerSubscription).where(
                CustomerSubscription.customer_id == customer.id,
                CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
            )
        ).scalar_one_or_none()

        if sub is None:
            return "FREE"
        return sub.plan

    def can_use(self, customer: CustomerAccount, capability_id: str) -> bool:
        """Check if a customer has access to a specific capability.

        Returns False if the capability doesn't exist or is not in the
        customer's plan.
        """
        plan = self._get_customer_plan(customer)
        plan_caps = get_capabilities_for_plan(plan)
        return capability_id in plan_caps

    def list_available(self, customer: CustomerAccount) -> list[CapabilityInfo]:
        """Return all capabilities the customer currently has access to."""
        plan = self._get_customer_plan(customer)
        plan_caps = get_capabilities_for_plan(plan)

        result: list[CapabilityInfo] = []
        for cap_id in plan_caps:
            cap = _CAPABILITY_BY_ID.get(cap_id)
            if cap and cap.status == "active":
                result.append(self._to_info(cap))
        return result

    def list_locked(self, customer: CustomerAccount) -> list[CapabilityInfo]:
        """Return capabilities available in higher tiers but not in the customer's plan.

        These are shown as 'locked' or 'upgrade to unlock' in the UI.
        Only includes active (non-upcoming) capabilities.
        """
        plan = self._get_customer_plan(customer)
        plan_caps = get_capabilities_for_plan(plan)

        result: list[CapabilityInfo] = []
        for cap in all_active_capabilities():
            if cap.id not in plan_caps:
                result.append(self._to_info(cap))
        return result

    def list_upcoming(self) -> list[CapabilityInfo]:
        """Return all upcoming capabilities (not yet available in any plan)."""
        return [self._to_info(cap) for cap in all_upcoming_capabilities()]

    @staticmethod
    def _to_info(cap: Capability) -> CapabilityInfo:
        """Convert a Capability dataclass to a CapabilityInfo Pydantic model."""
        return CapabilityInfo(
            id=cap.id,
            display_name=cap.display_name,
            description=cap.description,
            category=cap.category,
            minimum_version=cap.minimum_version,
            status=cap.status,
        )

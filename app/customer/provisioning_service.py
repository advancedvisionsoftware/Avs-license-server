"""Automatic Free Product Entitlement provisioning service.

When an authenticated customer requests provisioning for a product:
1. Find the product by internal_code.
2. Check for any ACTIVE entitlement.
3. If one exists (any edition), return it.
4. If none exists, create a FREE entitlement automatically.

This is idempotent — repeated calls never create duplicates.
"""

from __future__ import annotations

import logging
from datetime import datetime
from datetime import timezone as dt_timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.customer_entitlement import (
    ActivationType,
    CustomerEntitlement,
    Edition,
    EntitlementSource,
    EntitlementStatus,
)
from app.models.product import Product

log = logging.getLogger("avs_license_server.provisioning")


# ── Paid editions that should block FREE provisioning ────────

_PAID_EDITIONS = {Edition.PROFESSIONAL.value, Edition.ULTIMATE.value, Edition.TOTAL_SECURITY.value}


def provision_free_entitlement(db: Session, customer_id: str, product_code: str) -> dict[str, Any]:
    """Provision a FREE entitlement for a customer + product.

    Business rules:
    - If an ACTIVE entitlement exists (any edition), return it.
    - If a paid entitlement (PROFESSIONAL, ULTIMATE, TOTAL_SECURITY) exists
      in any non-DELETED status, return it without creating a FREE one.
    - If no entitlement exists, create a FREE one.
    - Cancelled/expired entitlements are NOT reactivated.
    - Idempotent: repeated calls never create duplicates.

    Raises:
        ValueError: If the product is not found or not active.

    Returns:
        Dict with the entitlement and whether it was newly created.
    """
    # 1. Find the product
    product = db.execute(
        select(Product).where(Product.internal_code == product_code)
    ).scalar_one_or_none()
    if product is None:
        raise ValueError(f"Product '{product_code}' not found")

    if product.status != "active":
        raise ValueError(f"Product '{product_code}' is not active")

    # 2. Check for any existing entitlement for this customer + product
    existing = db.execute(
        select(CustomerEntitlement).where(
            CustomerEntitlement.customer_id == customer_id,
            CustomerEntitlement.product_id == product.id,
        )
    ).scalars().all()

    # 3. If any ACTIVE entitlement exists, return it (any edition)
    for ent in existing:
        if ent.status == EntitlementStatus.ACTIVE.value:
            return _format_result(ent, product, created=False)

    # 4. If a paid entitlement exists in a non-terminal status (PENDING, SUSPENDED),
    #    return it without creating a FREE one. Cancelled/Expired paid entitlements
    #    do NOT block FREE provisioning.
    _TERMINAL_STATUSES = {EntitlementStatus.CANCELLED.value, EntitlementStatus.EXPIRED.value}
    for ent in existing:
        if ent.edition in _PAID_EDITIONS and ent.status not in _TERMINAL_STATUSES:
            return _format_result(ent, product, created=False)

    # 5. No active or paid entitlement — create FREE
    log.info("Creating FREE entitlement: customer=%s, product=%s", customer_id, product_code)
    now = datetime.now(dt_timezone.utc)
    entitlement = CustomerEntitlement(
        customer_id=customer_id,
        product_id=product.id,
        edition=Edition.FREE.value,
        status=EntitlementStatus.ACTIVE.value,
        source=EntitlementSource.AUTO_FREE.value,
        activation_type=ActivationType.LIFETIME.value,
        valid_from=now,
        valid_until=None,
        auto_renew=False,
    )
    db.add(entitlement)
    db.commit()

    return _format_result(entitlement, product, created=True)


def _format_result(
    entitlement: CustomerEntitlement,
    product: Product,
    *,
    created: bool,
) -> dict[str, Any]:
    """Format the provisioning response."""
    return {
        "entitlement": {
            "uuid": entitlement.uuid,
            "product_code": product.internal_code,
            "product_name": product.name,
            "edition": entitlement.edition,
            "status": entitlement.status,
            "activation_type": entitlement.activation_type,
            "valid_from": _iso(entitlement.valid_from),
            "valid_until": _iso(entitlement.valid_until),
            "auto_renew": entitlement.auto_renew,
        },
        "created": created,
    }


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=dt_timezone.utc)
    return dt.isoformat()

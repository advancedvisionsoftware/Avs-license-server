"""Customer Entitlement service layer.

Business logic for creating, retrieving, and managing customer entitlements.
Admin functions handle CRUD; customer functions are read-only.
"""

from __future__ import annotations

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

# ── Validation sets ───────────────────────────────────────────

_VALID_EDITIONS = {e.value for e in Edition}
_VALID_STATUSES = {s.value for s in EntitlementStatus}
_VALID_SOURCES = {s.value for s in EntitlementSource}
_VALID_ACTIVATION_TYPES = {a.value for a in ActivationType}


def _utcnow(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=dt_timezone.utc)
    return dt


def _normalize_product_name(product_code: str | None, name: str | None) -> str | None:
    """Normalize product names to AVS AI Shield branding."""
    if product_code == "optimizer":
        return "AVS AI Shield : Security & PC Intelligence"
    return name


def _entitlement_to_dict(e: CustomerEntitlement, product: Product | None = None) -> dict[str, Any]:
    """Convert entitlement to dict, optionally with product info pre-loaded."""
    product_name = _normalize_product_name(
        product.internal_code if product else (e.product.internal_code if e.product else None),
        product.name if product else (e.product.name if e.product else None),
    )
    product_code = product.internal_code if product else (e.product.internal_code if e.product else None)
    return {
        "id": e.id,
        "uuid": e.uuid,
        "customer_id": e.customer_id,
        "product_id": e.product_id,
        "product_name": product_name,
        "product_code": product_code,
        "edition": e.edition,
        "status": e.status,
        "source": e.source,
        "activation_type": e.activation_type,
        "valid_from": _utcnow(e.valid_from).isoformat() if e.valid_from else None,
        "valid_until": _utcnow(e.valid_until).isoformat() if e.valid_until else None,
        "auto_renew": e.auto_renew,
        "seat_count": e.seat_count,
        "subscription_id": e.subscription_id,
        "order_id": e.order_id,
        "created_at": _utcnow(e.created_at).isoformat() if e.created_at else None,
        "updated_at": _utcnow(e.updated_at).isoformat() if e.updated_at else None,
    }


def _to_customer_response(e: CustomerEntitlement, product: Product | None = None) -> dict[str, Any]:
    """Convert to customer-safe dict (no admin-only fields)."""
    product_name = _normalize_product_name(
        product.internal_code if product else (e.product.internal_code if e.product else None),
        product.name if product else (e.product.name if e.product else None),
    )
    product_code = product.internal_code if product else (e.product.internal_code if e.product else None)
    return {
        "uuid": e.uuid,
        "product_code": product_code,
        "product_name": product_name,
        "edition": e.edition,
        "status": e.status,
        "activation_type": e.activation_type,
        "valid_from": _utcnow(e.valid_from).isoformat() if e.valid_from else None,
        "valid_until": _utcnow(e.valid_until).isoformat() if e.valid_until else None,
        "auto_renew": e.auto_renew,
        "seat_count": e.seat_count,
    }


# ── Customer Functions (read-only) ────────────────────────────


def list_customer_entitlements(db: Session, customer_id: str) -> list[dict[str, Any]]:
    """Return all entitlements for a customer, with product info eager-loaded."""
    results = db.execute(
        select(CustomerEntitlement, Product)
        .join(Product, CustomerEntitlement.product_id == Product.id)
        .where(CustomerEntitlement.customer_id == customer_id)
        .order_by(CustomerEntitlement.created_at.desc())
    ).all()

    return [_to_customer_response(e, p) for e, p in results]


def get_customer_entitlement_codes(db: Session, customer_id: str) -> set[str]:
    """Return the set of product codes the customer has ACTIVE entitlements for.

    Used by the dashboard to determine ownership.
    """
    results = db.execute(
        select(Product.internal_code)
        .join(CustomerEntitlement, CustomerEntitlement.product_id == Product.id)
        .where(
            CustomerEntitlement.customer_id == customer_id,
            CustomerEntitlement.status == EntitlementStatus.ACTIVE.value,
        )
    ).scalars().all()

    return set(results)


def get_customer_edition_map(db: Session, customer_id: str) -> dict[str, str]:
    """Return {product_code: edition} for all ACTIVE entitlements.

    Used by the dashboard to show edition per owned product.
    """
    results = db.execute(
        select(Product.internal_code, CustomerEntitlement.edition)
        .join(CustomerEntitlement, CustomerEntitlement.product_id == Product.id)
        .where(
            CustomerEntitlement.customer_id == customer_id,
            CustomerEntitlement.status == EntitlementStatus.ACTIVE.value,
        )
    ).all()

    return {code: edition for code, edition in results}


# ── Admin Functions (CRUD) ────────────────────────────────────


def create_entitlement(db: Session, **kwargs: Any) -> dict[str, Any]:
    """Create a new entitlement. Validates enums and checks for duplicates.

    Raises:
        ValueError: If enums are invalid, customer/product not found, or
                    a duplicate ACTIVE entitlement exists for the same
                    customer + product + edition.
    """
    edition = kwargs.get("edition", "")
    if edition not in _VALID_EDITIONS:
        raise ValueError(f"Invalid edition: {edition}. Must be one of {sorted(_VALID_EDITIONS)}")

    status = kwargs.get("status", EntitlementStatus.ACTIVE.value)
    if status not in _VALID_STATUSES:
        raise ValueError(f"Invalid status: {status}. Must be one of {sorted(_VALID_STATUSES)}")

    source = kwargs.get("source", EntitlementSource.ADMIN.value)
    if source not in _VALID_SOURCES:
        raise ValueError(f"Invalid source: {source}. Must be one of {sorted(_VALID_SOURCES)}")

    activation_type = kwargs.get("activation_type", ActivationType.LIFETIME.value)
    if activation_type not in _VALID_ACTIVATION_TYPES:
        raise ValueError(f"Invalid activation_type: {activation_type}. Must be one of {sorted(_VALID_ACTIVATION_TYPES)}")

    customer_id = kwargs["customer_id"]
    product_id = kwargs["product_id"]

    # Check for duplicate (same customer + product + edition + ACTIVE status)
    existing = db.execute(
        select(CustomerEntitlement).where(
            CustomerEntitlement.customer_id == customer_id,
            CustomerEntitlement.product_id == product_id,
            CustomerEntitlement.edition == edition,
            CustomerEntitlement.status == EntitlementStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ValueError(
            f"Active entitlement already exists for customer {customer_id}, "
            f"product {product_id}, edition {edition}"
        )

    # Verify product exists
    product = db.get(Product, product_id)
    if product is None:
        raise ValueError(f"Product {product_id} not found")

    entitlement = CustomerEntitlement(
        customer_id=customer_id,
        product_id=product_id,
        edition=edition,
        status=status,
        source=source,
        activation_type=activation_type,
        valid_from=kwargs.get("valid_from") or datetime.now(dt_timezone.utc),
        valid_until=kwargs.get("valid_until"),
        auto_renew=kwargs.get("auto_renew", False),
        subscription_id=kwargs.get("subscription_id"),
        order_id=kwargs.get("order_id"),
    )
    db.add(entitlement)
    db.flush()

    db.commit()
    return _entitlement_to_dict(entitlement, product)


def list_entitlements(
    db: Session,
    *,
    customer_id: str | None = None,
    product_id: int | None = None,
    status: str | None = None,
    edition: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List entitlements with optional filters. Returns paginated result."""
    query = select(CustomerEntitlement, Product).join(
        Product, CustomerEntitlement.product_id == Product.id
    )
    count_query = select(CustomerEntitlement)

    if customer_id:
        query = query.where(CustomerEntitlement.customer_id == customer_id)
        count_query = count_query.where(CustomerEntitlement.customer_id == customer_id)
    if product_id:
        query = query.where(CustomerEntitlement.product_id == product_id)
        count_query = count_query.where(CustomerEntitlement.product_id == product_id)
    if status:
        query = query.where(CustomerEntitlement.status == status)
        count_query = count_query.where(CustomerEntitlement.status == status)
    if edition:
        query = query.where(CustomerEntitlement.edition == edition)
        count_query = count_query.where(CustomerEntitlement.edition == edition)

    total = db.execute(count_query).scalars().all()
    total_count = len(total)

    results = db.execute(
        query.order_by(CustomerEntitlement.id.desc()).limit(limit).offset(offset)
    ).all()

    items = [_entitlement_to_dict(e, p) for e, p in results]
    return {"items": items, "total": total_count, "limit": limit, "offset": offset}


def get_entitlement(db: Session, entitlement_id: int) -> dict[str, Any] | None:
    """Get a single entitlement by ID."""
    e = db.get(CustomerEntitlement, entitlement_id)
    if e is None:
        return None
    return _entitlement_to_dict(e)


def update_entitlement(db: Session, entitlement_id: int, **kwargs: Any) -> dict[str, Any]:
    """Update an entitlement. Only non-None values are applied.

    Raises:
        ValueError: If entitlement not found or enum values are invalid.
    """
    e = db.get(CustomerEntitlement, entitlement_id)
    if e is None:
        raise ValueError("Entitlement not found")

    if "edition" in kwargs and kwargs["edition"] is not None:
        if kwargs["edition"] not in _VALID_EDITIONS:
            raise ValueError(f"Invalid edition: {kwargs['edition']}")
    if "status" in kwargs and kwargs["status"] is not None:
        if kwargs["status"] not in _VALID_STATUSES:
            raise ValueError(f"Invalid status: {kwargs['status']}")
    if "source" in kwargs and kwargs["source"] is not None:
        if kwargs["source"] not in _VALID_SOURCES:
            raise ValueError(f"Invalid source: {kwargs['source']}")
    if "activation_type" in kwargs and kwargs["activation_type"] is not None:
        if kwargs["activation_type"] not in _VALID_ACTIVATION_TYPES:
            raise ValueError(f"Invalid activation_type: {kwargs['activation_type']}")

    for key, value in kwargs.items():
        if value is not None and hasattr(e, key):
            setattr(e, key, value)

    db.commit()
    return _entitlement_to_dict(e)


def delete_entitlement(db: Session, entitlement_id: int) -> dict[str, Any]:
    """Delete an entitlement.

    Raises:
        ValueError: If entitlement not found.
    """
    e = db.get(CustomerEntitlement, entitlement_id)
    if e is None:
        raise ValueError("Entitlement not found")

    db.delete(e)
    db.commit()
    return {"success": True, "message": "Entitlement deleted"}

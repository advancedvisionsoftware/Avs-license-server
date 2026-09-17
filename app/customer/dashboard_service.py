"""Customer Dashboard service layer.

Builds the aggregated dashboard response using optimized queries
to avoid N+1 patterns. Products, downloads, and licenses are fetched
in bulk; devices remains an empty array at this milestone but the
architecture supports adding them later without changing the response shape.
"""

from __future__ import annotations

from datetime import datetime
from datetime import timezone as dt_timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.customer_account import CustomerAccount
from app.models.product import Product, ProductDownload
from app.models.entitlement_license import EntitlementLicense
from app.models.device import Device
from app.customer.entitlement_service import get_customer_edition_map
from app.customer.subscription_service import get_subscription_summary
from app.customer.device_service import get_customer_devices, _get_device_limit


def _utcnow(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=dt_timezone.utc)
    return dt


def _normalize_product_name(product_code: str | None, name: str | None) -> str | None:
    """Normalize product names to the AVS AI Shield branding.

    Ensures the optimizer product is always displayed as 'AVS AI Shield : Security & PC Intelligence'
    regardless of what is stored in the database.
    """
    if product_code == "optimizer":
        return "AVS AI Shield : Security & PC Intelligence"
    return name


def get_dashboard(db: Session, customer: CustomerAccount) -> dict[str, Any]:
    """Build the full dashboard response for a customer.

    Uses a single query with selectinload to fetch products + their
    active downloads in one go, avoiding N+1 queries.
    """
    # ── Customer Summary + Subscription ───────────────────────
    sub_info = get_subscription_summary(db, customer.id)
    customer_summary: dict[str, Any] = {
        "id": customer.id,
        "first_name": customer.first_name,
        "last_name": customer.last_name,
        "display_name": customer.display_name,
        "email": customer.email,
        "phone_number": customer.phone_number,
        "account_status": customer.account_status,
        "email_verified": customer.email_verified,
        "phone_verified": customer.phone_verified,
        "created_at": _utcnow(customer.created_at).isoformat() if customer.created_at else None,
        "last_login": _utcnow(customer.last_login).isoformat() if customer.last_login else None,
        "plan": sub_info["plan"],
        "plan_status": sub_info["status"],
        "payment_status": sub_info["payment_status"],
        "plan_started_at": sub_info["started_at"],
        "plan_expires_at": sub_info["expires_at"],
    }

    # ── Products + Downloads (single query, eager-loaded) ────
    products_result = db.execute(
        select(Product)
        .where(Product.status == "active")
        .order_by(Product.sort_order.asc(), Product.name.asc())
        .options(selectinload(Product.downloads))
    ).scalars().all()

    # ── Ownership: all customers own active products ──
    # FREE customers get FREE edition; PRO customers get PROFESSIONAL edition
    edition_map = get_customer_edition_map(db, customer.id)
    is_pro = sub_info["plan"] == "PROFESSIONAL"

    products: list[dict[str, Any]] = []
    downloads: list[dict[str, Any]] = []

    for p in products_result:
        owned = True  # All authenticated customers can use the product
        products.append({
            "code": p.internal_code,
            "name": _normalize_product_name(p.internal_code, p.name),
            "category": p.category,
            "platform": p.platform,
            "current_version": p.current_version,
            "download_url": p.download_url,
            "owned": owned,
            "edition": edition_map.get(p.internal_code) or ("PROFESSIONAL" if is_pro else "FREE"),
            "trial_available": p.supports_trial,
            "subscription_available": p.supports_subscription,
        })

        for dl in p.downloads:
            if dl.is_active:
                downloads.append({
                    "product": p.internal_code,
                    "platform": dl.platform,
                    "download_url": dl.download_url,
                    "version": dl.version,
                })

        # Fallback: if no ProductDownload records, use the product's download_url
        if not any(d["product"] == p.internal_code for d in downloads) and p.download_url:
            downloads.append({
                "product": p.internal_code,
                "platform": p.platform or "Windows",
                "download_url": p.download_url,
                "version": p.current_version,
            })

    # ── Licenses (single query with product eager-loaded) ────
    licenses_result = db.execute(
        select(EntitlementLicense)
        .where(EntitlementLicense.customer_id == customer.id)
        .order_by(EntitlementLicense.created_at.desc())
        .options(selectinload(EntitlementLicense.devices))
    ).scalars().all()

    licenses: list[dict[str, Any]] = []
    for lic in licenses_result:
        product_name = _normalize_product_name(
            lic.product.internal_code if lic.product else None,
            lic.product.name if lic.product else None,
        )
        product_code = lic.product.internal_code if lic.product else None
        # PCs activated with this key (one key covers seat_count devices)
        bound_devices = [
            d.device_name for d in (lic.devices or [])
            if d.status == "active" and d.device_name
        ]
        licenses.append({
            "uuid": lic.uuid,
            "license_key": lic.license_key,
            "product_code": product_code,
            "product_name": product_name,
            "edition": lic.edition,
            "status": lic.status,
            "activation_type": lic.activation_type,
            "issuance_type": lic.issuance_type,
            "issued_at": _utcnow(lic.issued_at).isoformat() if lic.issued_at else None,
            "expires_at": _utcnow(lic.expires_at).isoformat() if lic.expires_at else None,
            "signature": lic.signature,
            "device_names": bound_devices,
            "device_count": len(bound_devices),
            "device_limit": _get_device_limit(db, lic),
        })

    # ── Account Summary ──────────────────────────────────────
    account: dict[str, Any] = {
        "theme": customer.theme_preference,
        "language": customer.preferred_language,
        "timezone": customer.timezone,
        "notification_preferences": customer.notification_preferences,
    }

    # ── Devices ──────────────────────────────────────────────
    devices = get_customer_devices(db, customer.id)

    # ── Software Status ─────────────────────────────────────
    from app.customer.device_service import get_software_status
    software_status = get_software_status(db, customer.id)

    # ── My License Section ───────────────────────────────────
    from app.customer.device_service import _get_active_license, get_device_count
    active_license = _get_active_license(db, customer.id)
    max_devices = 1
    active_device_count = 0
    if active_license is not None:
        # Device limit = purchased seats on the single license key
        max_devices = _get_device_limit(db, active_license)
        active_device_count = get_device_count(db, active_license.id, active_only=True)

    my_license: dict[str, Any] = {
        "subscription_plan": sub_info["plan"],
        "subscription_status": sub_info["status"],
        "subscription_started_at": sub_info["started_at"],
        "subscription_expires_at": sub_info["expires_at"],
        "license_status": None,
        "license_key": None,
        "license_edition": None,
        "license_expires_at": None,
        "license_issuance_type": None,
        "device_limit": max_devices,
        "registered_devices": active_device_count,
        "devices": devices,
        "last_sync": _utcnow(datetime.now(dt_timezone.utc)).isoformat() if devices else None,
    }

    if licenses:
        lic = licenses[0]  # Most recent license
        my_license.update({
            "license_status": lic["status"],
            "license_key": lic["license_key"],
            "license_edition": lic["edition"],
            "license_expires_at": lic["expires_at"],
            "license_issuance_type": lic.get("issuance_type"),
        })

    return {
        "customer": customer_summary,
        "products": products,
        "licenses": licenses,
        "devices": devices,
        "downloads": downloads,
        "account": account,
        "my_license": my_license,
        "software_status": software_status,
    }

"""Customer Dashboard service layer.

Builds the aggregated dashboard response using optimized queries
to avoid N+1 patterns. Products and downloads are fetched in bulk;
licenses and devices are empty arrays at this milestone but the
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
from app.customer.entitlement_service import get_customer_edition_map


def _utcnow(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=dt_timezone.utc)
    return dt


def get_dashboard(db: Session, customer: CustomerAccount) -> dict[str, Any]:
    """Build the full dashboard response for a customer.

    Uses a single query with selectinload to fetch products + their
    active downloads in one go, avoiding N+1 queries.
    """
    # ── Customer Summary ─────────────────────────────────────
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
    }

    # ── Products + Downloads (single query, eager-loaded) ────
    products_result = db.execute(
        select(Product)
        .where(Product.status == "active")
        .order_by(Product.sort_order.asc(), Product.name.asc())
        .options(selectinload(Product.downloads))
    ).scalars().all()

    # ── Entitlements (single query for ownership + edition) ──
    edition_map = get_customer_edition_map(db, customer.id)

    products: list[dict[str, Any]] = []
    downloads: list[dict[str, Any]] = []

    for p in products_result:
        owned = p.internal_code in edition_map
        products.append({
            "code": p.internal_code,
            "name": p.name,
            "category": p.category,
            "platform": p.platform,
            "current_version": p.current_version,
            "download_url": p.download_url,
            "owned": owned,
            "edition": edition_map.get(p.internal_code),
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

    # ── Account Summary ──────────────────────────────────────
    account: dict[str, Any] = {
        "theme": customer.theme_preference,
        "language": customer.preferred_language,
        "timezone": customer.timezone,
        "notification_preferences": customer.notification_preferences,
    }

    return {
        "customer": customer_summary,
        "products": products,
        "licenses": [],
        "devices": [],
        "downloads": downloads,
        "account": account,
    }

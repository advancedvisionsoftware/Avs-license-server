"""Customer-facing product catalog service layer.

Read-only operations that expose only public, active products.
No admin-only information is leaked.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.product import Product, ProductDownload
from app.config.platform_config import product_code_variants


def _download_to_dict(dl: ProductDownload) -> dict[str, Any]:
    return {
        "platform": dl.platform,
        "download_url": dl.download_url,
        "file_size": dl.file_size,
        "version": dl.version,
    }


def _product_to_dict(p: Product) -> dict[str, Any]:
    code = p.internal_code
    name = p.name
    short_name = p.short_name
    description = p.description
    category = p.category

    if code == "optimizer":
        name = "AVS AI Shield : Security & PC Intelligence"
        short_name = "AI Security & PC Intelligence"
        description = "AI-powered security and PC intelligence suite — protect, analyze, and optimize your Windows PC."
        category = "Security & PC Intelligence"

    return {
        "uuid": p.uuid,
        "code": code,
        "name": name,
        "short_name": short_name,
        "description": description,
        "category": category,
        "product_type": p.product_type,
        "edition": p.edition,
        "current_version": p.current_version,
        "platform": p.platform,
        "download_url": p.download_url,
        "icon": p.icon,
        "is_free": p.is_free,
        "supports_trial": p.supports_trial,
        "supports_subscription": p.supports_subscription,
        "max_devices": p.max_devices,
        "downloads": [
            _download_to_dict(dl) for dl in p.downloads if dl.is_active
        ],
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
    }


def list_public_products(db: Session) -> list[dict[str, Any]]:
    """Return all active, non-retired products ordered by sort_order."""
    products = db.execute(
        select(Product)
        .where(Product.status == "active")
        .order_by(Product.sort_order.asc(), Product.name.asc())
    ).scalars().all()
    return [_product_to_dict(p) for p in products]


def get_product_by_code(db: Session, code: str) -> dict[str, Any] | None:
    """Return a single active product by its internal_code."""
    p = db.execute(
        select(Product).where(
            Product.internal_code.in_(product_code_variants(code)),
            Product.status == "active",
        ).order_by(Product.internal_code != code)
    ).scalars().first()
    if p is None:
        return None
    return _product_to_dict(p)

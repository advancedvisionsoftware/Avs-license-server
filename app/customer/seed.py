"""Seed the product catalog with initial products and downloads.

Called from migration 0009 and also importable for tests.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.product import Product, ProductDownload


def seed_products(session: Session) -> None:
    """Seed the optimizer product and its download. Idempotent."""
    existing = session.execute(
        select(Product).where(Product.internal_code == "optimizer")
    ).scalar_one_or_none()

    if existing is None:
        p = Product(
            name="AVS Shield Optimizer",
            internal_code="optimizer",
            short_name="Optimizer",
            display_name="AVS Shield Optimizer",
            description="All-in-one PC optimization suite — clean, protect, and speed up your PC.",
            category="Utility",
            product_type="software",
            edition="Standard",
            current_version="1.0.0",
            platform="Windows",
            download_url="https://downloads.avsshield.com/optimizer/AVS-Shield-Optimizer-Setup.exe",
            website="https://avsshield.com/optimizer",
            support_email="support@avsshield.com",
            icon="/icons/optimizer.png",
            status="active",
            sort_order=1,
            is_free=True,
            supports_trial=False,
            supports_subscription=True,
        )
        session.add(p)
        session.flush()

        dl = ProductDownload(
            product_id=p.id,
            platform="Windows",
            download_url="https://downloads.avsshield.com/optimizer/AVS-Shield-Optimizer-Setup.exe",
            version="1.0.0",
            file_size=None,
            is_active=True,
        )
        session.add(dl)
        session.commit()

"""Seed the product catalog with initial products and downloads.

Called from migration 0009 and also importable for tests.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.product import Product, ProductDownload
from app.models.product_release import Platform, ProductRelease, ReleaseChannel


def seed_products(session: Session) -> None:
    """Seed the AVS AI Shield : Security & PC Intelligence product and its download. Idempotent."""
    existing = session.execute(
        select(Product).where(Product.internal_code == "optimizer")
    ).scalar_one_or_none()

    if existing is None:
        p = Product(
            name="AVS AI Shield : Security & PC Intelligence",
            internal_code="optimizer",
            short_name="Optimizer",
            display_name="AVS AI Shield : Security & PC Intelligence",
            description="All-in-one PC optimization suite — clean, protect, and speed up your PC.",
            category="Utility",
            product_type="software",
            edition="Standard",
            current_version="1.0.0",
            platform="Windows",
            download_url="https://downloads.avsshield.com/optimizer/AVS-Shield-Optimizer-Setup.exe",
            website="https://avsshield.com/optimizer",
            support_email="help@avsshield.com",
            icon="/icons/optimizer.png",
            status="active",
            sort_order=1,
            is_free=True,
            supports_trial=False,
            supports_subscription=True,
            max_devices=3,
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

    # Seed initial product release
    seed_product_releases(session)


def seed_product_releases(session: Session) -> None:
    """Seed the initial AVS AI Shield : Security & PC Intelligence 1.0.0 STABLE WINDOWS_X64 release. Idempotent."""
    product = session.execute(
        select(Product).where(Product.internal_code == "optimizer")
    ).scalar_one_or_none()

    if product is None:
        return

    existing = session.execute(
        select(ProductRelease).where(
            ProductRelease.product_id == product.id,
            ProductRelease.version == "1.0.0",
            ProductRelease.release_channel == ReleaseChannel.STABLE.value,
            ProductRelease.platform == Platform.WINDOWS_X64.value,
        )
    ).scalar_one_or_none()

    if existing is None:
        release = ProductRelease(
            uuid=str(__import__("uuid").uuid4()),
            product_id=product.id,
            version="1.0.0",
            release_channel=ReleaseChannel.STABLE.value,
            platform=Platform.WINDOWS_X64.value,
            release_notes="Initial public release.",
            download_url="https://downloads.avsshield.com/optimizer/AVS-Shield-Optimizer-Setup-1.0.0.exe",
            sha256_checksum="placeholder-checksum-0000000000000000000000000000000000000000000000000000000000000000",
            file_size=None,
            minimum_supported_version=None,
            force_update=False,
            published=True,
            published_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
        )
        session.add(release)
        session.commit()

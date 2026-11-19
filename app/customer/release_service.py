"""Release Service — business logic for product release / manifest management.

This service is deliberately separate from the admin_service release functions
(which operate on the older ``releases`` table).  This service operates on the
``product_releases`` table and is the single source of truth for the Product
Manifest API.

Methods:
    create_release()
    update_release()
    delete_release()
    publish_release()
    get_latest_stable_release()
    get_manifest()
    list_releases()
    get_release()
"""

from __future__ import annotations

import uuid as _uuid
from datetime import datetime, timezone as dt_timezone
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session
from app.config.platform_config import product_code_variants

from app.models.product import Product
from app.models.product_release import Platform, ProductRelease, ReleaseChannel


# ── Helpers ───────────────────────────────────────────────────


_VALID_CHANNELS = {c.value for c in ReleaseChannel}
_VALID_PLATFORMS = {p.value for p in Platform}


def _utcnow() -> datetime:
    return datetime.now(dt_timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=dt_timezone.utc)
    return dt.isoformat()


def _normalize_product_name(product_code: str | None, name: str | None) -> str | None:
    """Normalize product names to AVS AI Shield branding."""
    if product_code == "optimizer":
        return "AVS AI Shield : Security & PC Intelligence"
    return name


def _to_dict(release: ProductRelease, product: Product | None = None) -> dict[str, Any]:
    """Convert a ProductRelease to a dict, optionally with product info."""
    product_code = (
        product.internal_code if product
        else (release.product.internal_code if release.product else None)
    )
    product_name = _normalize_product_name(
        product_code,
        product.name if product else (release.product.name if release.product else None),
    )
    return {
        "id": release.id,
        "uuid": release.uuid,
        "product_id": release.product_id,
        "product_code": product_code,
        "product_name": product_name,
        "version": release.version,
        "release_channel": release.release_channel,
        "platform": release.platform,
        "release_notes": release.release_notes,
        "download_url": release.download_url,
        "sha256_checksum": release.sha256_checksum,
        "file_size": release.file_size,
        "minimum_supported_version": release.minimum_supported_version,
        "force_update": release.force_update,
        "published": release.published,
        "published_at": _iso(release.published_at),
        "created_at": _iso(release.created_at),
        "updated_at": _iso(release.updated_at),
    }


def _to_manifest(release: ProductRelease, product: Product) -> dict[str, Any]:
    """Convert a ProductRelease to a customer-facing manifest dict."""
    return {
        "product_code": product.internal_code,
        "product_name": _normalize_product_name(product.internal_code, product.name),
        "current_version": release.version,
        "minimum_supported_version": release.minimum_supported_version,
        "release_channel": release.release_channel,
        "platform": release.platform,
        "download_url": release.download_url,
        "sha256": release.sha256_checksum,
        "file_size": release.file_size,
        "release_notes": release.release_notes,
        "force_update": release.force_update,
        "published_at": _iso(release.published_at),
    }


# ── Semantic version parsing ──────────────────────────────────


def _parse_semver(version: str) -> tuple[int, int, int]:
    """Parse a semver string like '1.2.3' into (1, 2, 3). Non-numeric parts are treated as 0."""
    parts = version.strip().lstrip("v").split(".")
    nums: list[int] = []
    for part in parts[:3]:
        # Strip any pre-release suffix (e.g. '1-rc1')
        numeric = ""
        for ch in part:
            if ch.isdigit():
                numeric += ch
            else:
                break
        nums.append(int(numeric) if numeric else 0)
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


# ── Service ───────────────────────────────────────────────────


class ReleaseService:
    """Dedicated service for product release / manifest management."""

    # ── Create ────────────────────────────────────────────────

    @staticmethod
    def create_release(
        db: Session,
        *,
        product_id: int,
        version: str,
        release_channel: str = ReleaseChannel.STABLE.value,
        platform: str = Platform.WINDOWS_X64.value,
        release_notes: str | None = None,
        download_url: str | None = None,
        sha256_checksum: str | None = None,
        file_size: int | None = None,
        minimum_supported_version: str | None = None,
        force_update: bool = False,
        published: bool = False,
    ) -> dict[str, Any]:
        """Create a new product release."""
        # Validate product exists
        product = db.execute(
            select(Product).where(Product.id == product_id)
        ).scalar_one_or_none()
        if product is None:
            raise ValueError(f"Product {product_id} not found")

        # Validate enums
        if release_channel not in _VALID_CHANNELS:
            raise ValueError(
                f"Invalid release_channel '{release_channel}'. Must be one of: {', '.join(sorted(_VALID_CHANNELS))}"
            )
        if platform not in _VALID_PLATFORMS:
            raise ValueError(
                f"Invalid platform '{platform}'. Must be one of: {', '.join(sorted(_VALID_PLATFORMS))}"
            )

        release = ProductRelease(
            uuid=str(_uuid.uuid4()),
            product_id=product_id,
            version=version,
            release_channel=release_channel,
            platform=platform,
            release_notes=release_notes,
            download_url=download_url,
            sha256_checksum=sha256_checksum,
            file_size=file_size,
            minimum_supported_version=minimum_supported_version,
            force_update=force_update,
            published=published,
            published_at=_utcnow() if published else None,
        )
        db.add(release)
        db.commit()
        db.refresh(release)
        return _to_dict(release, product)

    # ── Read ──────────────────────────────────────────────────

    @staticmethod
    def get_release(db: Session, release_id: int) -> dict[str, Any]:
        """Get a single release by ID."""
        release = db.execute(
            select(ProductRelease).where(ProductRelease.id == release_id)
        ).scalar_one_or_none()
        if release is None:
            raise ValueError(f"Release {release_id} not found")
        return _to_dict(release)

    @staticmethod
    def list_releases(
        db: Session,
        *,
        product_id: int | None = None,
        version: str | None = None,
        platform: str | None = None,
        release_channel: str | None = None,
        published: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """List releases with optional filters."""
        stmt = select(ProductRelease, Product).join(
            Product, ProductRelease.product_id == Product.id
        )

        if product_id is not None:
            stmt = stmt.where(ProductRelease.product_id == product_id)
        if version is not None:
            stmt = stmt.where(ProductRelease.version == version)
        if platform is not None:
            stmt = stmt.where(ProductRelease.platform == platform)
        if release_channel is not None:
            stmt = stmt.where(ProductRelease.release_channel == release_channel)
        if published is not None:
            stmt = stmt.where(ProductRelease.published == published)

        # Count total
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = db.execute(count_stmt).scalar_one()

        # Apply ordering and pagination
        stmt = stmt.order_by(desc(ProductRelease.created_at)).limit(limit).offset(offset)
        results = db.execute(stmt).all()

        items = [_to_dict(r, p) for r, p in results]
        return {"items": items, "total": total}

    # ── Update ────────────────────────────────────────────────

    @staticmethod
    def update_release(db: Session, release_id: int, **kwargs: Any) -> dict[str, Any]:
        """Update a release. Only provided fields are changed."""
        release = db.execute(
            select(ProductRelease).where(ProductRelease.id == release_id)
        ).scalar_one_or_none()
        if release is None:
            raise ValueError(f"Release {release_id} not found")

        # Validate enums if provided
        if "release_channel" in kwargs and kwargs["release_channel"] is not None:
            if kwargs["release_channel"] not in _VALID_CHANNELS:
                raise ValueError(
                    f"Invalid release_channel. Must be one of: {', '.join(sorted(_VALID_CHANNELS))}"
                )
        if "platform" in kwargs and kwargs["platform"] is not None:
            if kwargs["platform"] not in _VALID_PLATFORMS:
                raise ValueError(
                    f"Invalid platform. Must be one of: {', '.join(sorted(_VALID_PLATFORMS))}"
                )

        # Handle published transition
        if "published" in kwargs and kwargs["published"] is not None:
            if kwargs["published"] and not release.published:
                release.published_at = _utcnow()
            elif not kwargs["published"] and release.published:
                release.published_at = None

        for key, value in kwargs.items():
            if value is not None and hasattr(release, key):
                setattr(release, key, value)

        db.commit()
        db.refresh(release)
        return _to_dict(release)

    # ── Delete ────────────────────────────────────────────────

    @staticmethod
    def delete_release(db: Session, release_id: int) -> dict[str, Any]:
        """Delete a release."""
        release = db.execute(
            select(ProductRelease).where(ProductRelease.id == release_id)
        ).scalar_one_or_none()
        if release is None:
            raise ValueError(f"Release {release_id} not found")
        db.delete(release)
        db.commit()
        return {"success": True, "message": f"Release {release_id} deleted"}

    # ── Publish ───────────────────────────────────────────────

    @staticmethod
    def publish_release(db: Session, release_id: int) -> dict[str, Any]:
        """Mark a release as published."""
        release = db.execute(
            select(ProductRelease).where(ProductRelease.id == release_id)
        ).scalar_one_or_none()
        if release is None:
            raise ValueError(f"Release {release_id} not found")
        release.published = True
        release.published_at = _utcnow()
        db.commit()
        db.refresh(release)
        return _to_dict(release)

    # ── Latest stable release ─────────────────────────────────

    @staticmethod
    def get_latest_stable_release(
        db: Session,
        product_id: int,
        platform: str | None = None,
    ) -> ProductRelease | None:
        """Get the latest published STABLE release for a product.

        If platform is provided, filter to that platform.
        Latest is determined by published_at (descending), then by semver.
        """
        stmt = (
            select(ProductRelease)
            .where(
                ProductRelease.product_id == product_id,
                ProductRelease.release_channel == ReleaseChannel.STABLE.value,
                ProductRelease.published == True,  # noqa: E712
            )
            .order_by(desc(ProductRelease.published_at))
        )
        if platform is not None:
            stmt = stmt.where(ProductRelease.platform == platform)

        results = db.execute(stmt).scalars().all()
        if not results:
            return None

        # If multiple results, pick the one with the highest semver
        # (published_at ordering is primary, but semver is a tiebreaker)
        return max(results, key=lambda r: _parse_semver(r.version))

    # ── Manifest ──────────────────────────────────────────────

    @staticmethod
    def get_manifest(db: Session, product_code: str) -> dict[str, Any] | None:
        """Get the product manifest for the customer-facing API.

        Returns the latest published STABLE release for the product.
        If no published stable release exists, returns None.
        """
        product = db.execute(
            select(Product)
            .where(Product.internal_code.in_(product_code_variants(product_code)))
            .order_by(Product.internal_code != product_code)
        ).scalars().first()
        if product is None:
            return None

        release = ReleaseService.get_latest_stable_release(db, product.id)
        if release is None:
            return None

        return _to_manifest(release, product)

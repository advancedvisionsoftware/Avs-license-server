"""LicenseService — business logic for license issuance from entitlements.

Architecture:

    Customer → Entitlement → License → Device (future)

Business Rules:
    - A License can only be created from an ACTIVE entitlement.
    - Only one ACTIVE license may exist for an entitlement.
    - Repeated issuance requests return the existing ACTIVE license.
    - Cancelled, Suspended, or Expired entitlements cannot issue licenses.
    - License keys are unique, human-readable (AVS-XXXX-XXXX-XXXX-XXXX).
    - Every license is cryptographically signed by LicenseSigner.

Methods:
    issueLicense()       — Create or return existing license for an entitlement.
    findExisting()       — Find an existing ACTIVE license for an entitlement.
    reissue()            — Revoke old license and issue a new one.
    revoke()             — Revoke a license (set status to REVOKED).
    validateEntitlement()— Check that an entitlement is ACTIVE and can issue licenses.
"""

from __future__ import annotations

import logging
import os
import secrets
import uuid as _uuid
from datetime import datetime, timezone as dt_timezone
from typing import Any

from sqlalchemy import func, select

from app.config.platform_config import product_code_variants
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.customer.license_signer import LicenseSigner
from app.models.customer_entitlement import (
    CustomerEntitlement,
    Edition,
    EntitlementSource,
    EntitlementStatus,
    ActivationType,
)
from app.models.entitlement_license import EntitlementLicense, LicenseIssuanceType, LicenseStatus
from app.models.product import Product

log = logging.getLogger("avs_license_server.license")


# ── Helpers ───────────────────────────────────────────────────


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


def _generate_license_key(prefix: str = "AVS") -> str:
    """Generate a unique human-readable license key.

    Format: AVS-XXXX-XXXX-XXXX-XXXX
    Where each X group is 4 uppercase alphanumeric characters.
    """
    groups = []
    for _ in range(4):
        groups.append(secrets.token_hex(2).upper())  # 4 hex chars per group
    return f"{prefix}-{'-'.join(groups)}"


def _build_license_payload(license: EntitlementLicense) -> dict[str, Any]:
    """Build the canonical payload that gets signed."""
    return {
        "uuid": license.uuid,
        "license_key": license.license_key,
        "customer_id": license.customer_id,
        "entitlement_id": license.entitlement_id,
        "product_id": license.product_id,
        "edition": license.edition,
        "status": license.status,
        "activation_type": license.activation_type,
        "issuance_type": license.issuance_type,
        "issued_at": _iso(license.issued_at),
        "expires_at": _iso(license.expires_at),
    }


def _to_customer_dict(license: EntitlementLicense) -> dict[str, Any]:
    """Convert to customer-safe dict (no private metadata).

    Includes ``device_names`` — the PCs activated with this key — plus
    ``device_count``/``device_limit`` (one key covers seat_count PCs).
    """
    devices = getattr(license, "devices", None) or []
    active_names = [d.device_name for d in devices if d.status == "active" and d.device_name]
    return {
        "uuid": license.uuid,
        "license_key": license.license_key,
        "edition": license.edition,
        "status": license.status,
        "activation_type": license.activation_type,
        "issuance_type": license.issuance_type,
        "issued_at": _iso(license.issued_at),
        "expires_at": _iso(license.expires_at),
        "signature": license.signature,
        "device_names": active_names,
        "device_count": len(active_names),
    }


def _to_admin_dict(license: EntitlementLicense) -> dict[str, Any]:
    """Convert to admin dict (includes all fields)."""
    product = license.product
    return {
        "id": license.id,
        "uuid": license.uuid,
        "license_key": license.license_key,
        "customer_id": license.customer_id,
        "entitlement_id": license.entitlement_id,
        "product_id": license.product_id,
        "product_code": product.internal_code if product else None,
        "product_name": _normalize_product_name(product.internal_code if product else None, product.name if product else None),
        "edition": license.edition,
        "status": license.status,
        "activation_type": license.activation_type,
        "issuance_type": license.issuance_type,
        "issued_at": _iso(license.issued_at),
        "expires_at": _iso(license.expires_at),
        "last_refreshed_at": _iso(license.last_refreshed_at),
        "signature": license.signature,
        "public_metadata": license.public_metadata,
        "private_metadata": license.private_metadata,
        "created_at": _iso(license.created_at),
        "updated_at": _iso(license.updated_at),
    }


# ── Service ───────────────────────────────────────────────────


class LicenseService:
    """Service layer for license issuance from entitlements."""

    # ── Validate Entitlement ──────────────────────────────────

    @staticmethod
    def validateEntitlement(entitlement: CustomerEntitlement) -> None:
        """Validate that an entitlement can issue a license.

        Raises:
            ValueError: If the entitlement is not ACTIVE.
        """
        if entitlement.status != EntitlementStatus.ACTIVE.value:
            raise ValueError(
                f"Entitlement {entitlement.id} is {entitlement.status}, not ACTIVE. "
                f"Cannot issue license."
            )

    # ── Find Existing ─────────────────────────────────────────

    @staticmethod
    def findExisting(
        db: Session,
        entitlement_id: int,
    ) -> EntitlementLicense | None:
        """Find an existing ACTIVE license for an entitlement.

        Returns None if no ACTIVE license exists.
        """
        return db.execute(
            select(EntitlementLicense).where(
                EntitlementLicense.entitlement_id == entitlement_id,
                EntitlementLicense.status == LicenseStatus.ACTIVE.value,
            )
        ).scalar_one_or_none()

    # ── Issue License ─────────────────────────────────────────

    @staticmethod
    def issueLicense(
        db: Session,
        customer_id: str,
        product_code: str,
    ) -> dict[str, Any]:
        """Issue a license for a customer's ACTIVE entitlement for a product.

        Workflow:
            1. Find the product by code.
            2. Find the customer's ACTIVE entitlement for that product.
            3. If an ACTIVE license already exists, return it.
            4. Otherwise, create a new signed license.

        Returns:
            Dict with 'license' and 'issued' (True if newly created).

        Raises:
            ValueError: If product not found, no ACTIVE entitlement, or
                        entitlement is not ACTIVE.
        """
        # 1. Find product
        product = db.execute(
            select(Product)
            .where(Product.internal_code.in_(product_code_variants(product_code)))
            .order_by(Product.internal_code != product_code)
        ).scalars().first()
        if product is None:
            raise ValueError(f"Product '{product_code}' not found")

        # 2. Find ACTIVE entitlement for this customer + product
        entitlement = db.execute(
            select(CustomerEntitlement).where(
                CustomerEntitlement.customer_id == customer_id,
                CustomerEntitlement.product_id == product.id,
                CustomerEntitlement.status == EntitlementStatus.ACTIVE.value,
            )
        ).scalar_one_or_none()

        if entitlement is None:
            raise ValueError(
                f"No ACTIVE entitlement found for product '{product_code}'"
            )

        # 3. Check for existing ACTIVE license
        existing = LicenseService.findExisting(db, entitlement.id)
        if existing is not None:
            return {"license": _to_customer_dict(existing), "issued": False}

        # 4. Create new license
        settings = get_settings()
        now = _utcnow()

        # Determine expiry
        expires_at = None
        if entitlement.valid_until is not None:
            expires_at = entitlement.valid_until
            # Ensure timezone-aware
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=dt_timezone.utc)

        # Generate unique license key (retry on collision)
        for _ in range(10):
            license_key = _generate_license_key(settings.LICENSE_KEY_PREFIX)
            existing_key = db.execute(
                select(EntitlementLicense).where(
                    EntitlementLicense.license_key == license_key
                )
            ).scalar_one_or_none()
            if existing_key is None:
                break
        else:
            raise RuntimeError("Failed to generate unique license key after 10 attempts")

        license = EntitlementLicense(
            uuid=str(_uuid.uuid4()),
            license_key=license_key,
            customer_id=customer_id,
            entitlement_id=entitlement.id,
            product_id=product.id,
            edition=entitlement.edition,
            status=LicenseStatus.ACTIVE.value,
            activation_type=entitlement.activation_type,
            issuance_type=LicenseIssuanceType.MANUAL_ADMIN.value,
            issued_at=now,
            expires_at=expires_at,
            last_refreshed_at=now,
            signature="",  # Will be set after signing
            public_metadata={
                "product_code": product.internal_code,
                "product_name": _normalize_product_name(product.internal_code, product.name),
                "edition": entitlement.edition,
            },
            private_metadata={
                "source": entitlement.source,
                "entitlement_uuid": entitlement.uuid,
            },
        )

        # Sign the license
        signer = LicenseSigner()
        license.signature = signer.sign(_build_license_payload(license))

        db.add(license)
        db.flush()
        db.refresh(license)

        log.info("License created: customer=%s, product=%s, edition=%s, key=%s", customer_id, product_code, entitlement.edition, license.license_key[:8] + "...")
        return {"license": _to_customer_dict(license), "issued": True}

    # ── Reissue ───────────────────────────────────────────────

    @staticmethod
    def reissue(db: Session, license_id: int) -> dict[str, Any]:
        """Revoke an existing license and issue a new one for the same entitlement.

        The old license is set to REVOKED. A new license is created with a
        new key and signature.

        Raises:
            ValueError: If license not found or entitlement is no longer ACTIVE.
        """
        old_license = db.execute(
            select(EntitlementLicense).where(
                EntitlementLicense.id == license_id
            )
        ).scalar_one_or_none()
        if old_license is None:
            raise ValueError(f"License {license_id} not found")

        # Verify entitlement is still ACTIVE
        entitlement = db.execute(
            select(CustomerEntitlement).where(
                CustomerEntitlement.id == old_license.entitlement_id
            )
        ).scalar_one_or_none()
        if entitlement is None:
            raise ValueError("Associated entitlement not found")
        LicenseService.validateEntitlement(entitlement)

        # Revoke old license
        old_license.status = LicenseStatus.REVOKED.value

        # Issue new license
        settings = get_settings()
        now = _utcnow()

        expires_at = None
        if entitlement.valid_until is not None:
            expires_at = entitlement.valid_until
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=dt_timezone.utc)

        for _ in range(10):
            license_key = _generate_license_key(settings.LICENSE_KEY_PREFIX)
            existing_key = db.execute(
                select(EntitlementLicense).where(
                    EntitlementLicense.license_key == license_key
                )
            ).scalar_one_or_none()
            if existing_key is None:
                break
        else:
            raise RuntimeError("Failed to generate unique license key after 10 attempts")

        new_license = EntitlementLicense(
            uuid=str(_uuid.uuid4()),
            license_key=license_key,
            customer_id=old_license.customer_id,
            entitlement_id=old_license.entitlement_id,
            product_id=old_license.product_id,
            edition=entitlement.edition,
            status=LicenseStatus.ACTIVE.value,
            activation_type=old_license.activation_type,
            issued_at=now,
            expires_at=expires_at,
            last_refreshed_at=now,
            signature="",
            public_metadata=old_license.public_metadata,
            private_metadata=old_license.private_metadata,
        )

        signer = LicenseSigner()
        new_license.signature = signer.sign(_build_license_payload(new_license))

        db.add(new_license)
        db.commit()
        db.refresh(new_license)

        return _to_admin_dict(new_license)

    # ── Refresh ───────────────────────────────────────────────

    @staticmethod
    def refreshLicense(
        db: Session,
        customer_id: str,
    ) -> dict[str, Any]:
        """Refresh the customer's active license.

        Updates last_refreshed_at and re-signs the license. If the license
        has expired, returns the existing license with refreshed metadata
        but does NOT change the status (expiry is a business decision).

        Returns:
            Dict with 'license' (customer-safe dict) and 'refreshed' (bool).

        Raises:
            ValueError: If no active license exists for the customer.
        """
        license = db.execute(
            select(EntitlementLicense).where(
                EntitlementLicense.customer_id == customer_id,
                EntitlementLicense.status == LicenseStatus.ACTIVE.value,
            )
        ).scalar_one_or_none()

        if license is None:
            raise ValueError("No active license found for customer.")

        now = _utcnow()
        license.last_refreshed_at = now

        # Sync the license edition to the current entitlement edition so
        # Free-to-Pro upgrades are reflected without waiting for reissue.
        entitlement = db.execute(
            select(CustomerEntitlement).where(CustomerEntitlement.id == license.entitlement_id)
        ).scalar_one_or_none()
        if entitlement is not None:
            license.edition = entitlement.edition

        # Re-sign the license with updated timestamp
        signer = LicenseSigner()
        license.signature = signer.sign(_build_license_payload(license))

        db.flush()
        log.info("License refreshed: customer=%s, key=%s", customer_id, license.license_key[:8] + "...")

        result = _to_customer_dict(license)
        product = license.product
        result["activation_type"] = license.activation_type
        result["product_code"] = product.internal_code if product else None
        result["product_name"] = _normalize_product_name(product.internal_code if product else None, product.name if product else None)
        result["last_refreshed_at"] = _iso(license.last_refreshed_at)
        return {"license": result, "refreshed": True}

    # ── Get Customer License ──────────────────────────────────

    @staticmethod
    def getCustomerLicense(
        db: Session,
        customer_id: str,
    ) -> dict[str, Any] | None:
        """Get the customer's active license as a customer-safe dict.

        Returns None if no active license exists.
        """
        license = db.execute(
            select(EntitlementLicense).where(
                EntitlementLicense.customer_id == customer_id,
                EntitlementLicense.status == LicenseStatus.ACTIVE.value,
            )
        ).scalar_one_or_none()

        if license is None:
            return None

        result = _to_customer_dict(license)
        product = license.product
        result["product_code"] = product.internal_code if product else None
        result["product_name"] = _normalize_product_name(product.internal_code if product else None, product.name if product else None)
        result["activation_type"] = license.activation_type
        result["last_refreshed_at"] = _iso(license.last_refreshed_at)
        return result

    # ── Get All Customer Licenses ─────────────────────────────

    @staticmethod
    def getCustomerLicenses(
        db: Session,
        customer_id: str,
    ) -> list[dict[str, Any]]:
        """All of the customer's active licenses as customer-safe dicts.

        Normally a single key (one per purchase, covering seat_count
        devices) — the list shape keeps the API forward-compatible.
        """
        licenses = db.execute(
            select(EntitlementLicense).where(
                EntitlementLicense.customer_id == customer_id,
                EntitlementLicense.status == LicenseStatus.ACTIVE.value,
            ).order_by(EntitlementLicense.created_at.asc())
        ).scalars().all()

        results: list[dict[str, Any]] = []
        for license in licenses:
            result = _to_customer_dict(license)
            product = license.product
            result["product_code"] = product.internal_code if product else None
            result["product_name"] = _normalize_product_name(
                product.internal_code if product else None,
                product.name if product else None,
            )
            result["last_refreshed_at"] = _iso(license.last_refreshed_at)
            results.append(result)
        return results

    # ── Revoke ────────────────────────────────────────────────

    @staticmethod
    def revoke(db: Session, license_id: int) -> dict[str, Any]:
        """Revoke a license. Sets status to REVOKED.

        Raises:
            ValueError: If license not found.
        """
        license = db.execute(
            select(EntitlementLicense).where(
                EntitlementLicense.id == license_id
            )
        ).scalar_one_or_none()
        if license is None:
            raise ValueError(f"License {license_id} not found")

        license.status = LicenseStatus.REVOKED.value
        db.commit()
        db.refresh(license)
        return _to_admin_dict(license)

    # ── List (Admin) ──────────────────────────────────────────

    @staticmethod
    def listLicenses(
        db: Session,
        *,
        customer_id: str | None = None,
        product_id: int | None = None,
        edition: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """List licenses with optional filters."""
        stmt = select(EntitlementLicense)

        if customer_id is not None:
            stmt = stmt.where(EntitlementLicense.customer_id == customer_id)
        if product_id is not None:
            stmt = stmt.where(EntitlementLicense.product_id == product_id)
        if edition is not None:
            stmt = stmt.where(EntitlementLicense.edition == edition)
        if status is not None:
            stmt = stmt.where(EntitlementLicense.status == status)

        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = db.execute(count_stmt).scalar_one()

        stmt = stmt.order_by(EntitlementLicense.created_at.desc()).limit(limit).offset(offset)
        results = db.execute(stmt).scalars().all()

        items = [_to_admin_dict(l) for l in results]
        return {"items": items, "total": total}

    # ── Get (Admin) ───────────────────────────────────────────

    @staticmethod
    def getLicense(db: Session, license_id: int) -> dict[str, Any]:
        """Get a single license by ID.

        Raises:
            ValueError: If license not found.
        """
        license = db.execute(
            select(EntitlementLicense).where(
                EntitlementLicense.id == license_id
            )
        ).scalar_one_or_none()
        if license is None:
            raise ValueError(f"License {license_id} not found")
        return _to_admin_dict(license)

    # ── Redeem License Key ────────────────────────────────────

    @staticmethod
    def redeemLicense(
        db: Session,
        customer_id: str,
        license_key: str,
    ) -> dict[str, Any]:
        """Redeem a license key for a customer.

        Allows a customer to enter a license key (e.g. one generated by an
        admin and shared with them) and have it linked to their account.

        Security:
            - License must be ACTIVE.
            - Cannot redeem a license if the current owner has an ACTIVE
              PROFESSIONAL subscription (prevents hijacking).
            - Every redemption is fully audited via AuditLog.

        Workflow:
            1. Find the license by key (case-insensitive, stripped).
            2. Validate the license is ACTIVE.
            3. If the license already belongs to this customer, return it.
            4. If the license belongs to another customer, check that the
               current owner does not have an active subscription. If they
               do, reject the redemption to prevent hijacking.
            5. Reassign the license to the new customer.

        Returns:
            Dict with 'license' (customer-safe dict) and 'redeemed' (bool).

        Raises:
            ValueError: If license key not found, license is not ACTIVE,
                        or the current owner has an active subscription.
        """
        from app.models.audit_log import AuditLog
        from app.models.customer_subscription import (
            CustomerSubscription,
            SubscriptionStatus,
            SubscriptionPlan,
        )

        key = license_key.strip().upper()
        license = db.execute(
            select(EntitlementLicense).where(
                EntitlementLicense.license_key == key
            )
        ).scalar_one_or_none()

        if license is None:
            raise ValueError(f"License key '{key}' not found")

        if license.status != LicenseStatus.ACTIVE.value:
            raise ValueError(
                f"License is {license.status}, not ACTIVE. Cannot redeem."
            )

        # Already belongs to this customer
        if license.customer_id == customer_id:
            result = _to_customer_dict(license)
            product = license.product
            result["product_code"] = product.internal_code if product else None
            result["product_name"] = _normalize_product_name(product.internal_code if product else None, product.name if product else None)

            # Audit: customer viewed their own license via redeem
            audit = AuditLog(
                action="customer.license.redeem.self",
                entity_type="license",
                entity_id=str(license.id),
                description=f"Customer {customer_id} redeemed own license (no change)",
                performed_by=customer_id,
                license_id=license.id,
                metadata_={"license_key": key, "redeemed": False},
            )
            db.add(audit)

            return {"license": result, "redeemed": False}

        # Security check: prevent hijacking another customer's active subscription
        old_customer_id = license.customer_id
        old_customer_sub = db.execute(
            select(CustomerSubscription).where(
                CustomerSubscription.customer_id == old_customer_id,
                CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
                CustomerSubscription.plan == SubscriptionPlan.PROFESSIONAL.value,
            )
        ).scalar_one_or_none()

        if old_customer_sub is not None:
            raise ValueError(
                "This license is currently assigned to an active PROFESSIONAL "
                "subscription and cannot be redeemed by another customer."
            )

        # Reassign: create entitlement for the new customer
        product = license.product
        if product is None:
            raise ValueError("License has no associated product")

        # Check if customer already has an active entitlement for this product
        existing_ent = db.execute(
            select(CustomerEntitlement).where(
                CustomerEntitlement.customer_id == customer_id,
                CustomerEntitlement.product_id == product.id,
                CustomerEntitlement.status == EntitlementStatus.ACTIVE.value,
            )
        ).scalar_one_or_none()

        if existing_ent is not None:
            # Use existing entitlement
            entitlement = existing_ent
        else:
            # Create new entitlement
            now = _utcnow()
            expires_at = license.expires_at
            entitlement = CustomerEntitlement(
                customer_id=customer_id,
                product_id=product.id,
                edition=license.edition,
                status=EntitlementStatus.ACTIVE.value,
                source=EntitlementSource.ADMIN.value,
                activation_type=license.activation_type,
                valid_from=now,
                valid_until=expires_at,
            )
            db.add(entitlement)
            db.flush()

        # Upgrade subscription from FREE to PROFESSIONAL if the license is PRO
        if license.edition == Edition.PROFESSIONAL.value:
            from app.customer.subscription_service import upgrade_to_professional
            upgrade_to_professional(
                db,
                customer_id,
                reason="license_redeem",
                expires_at=license.expires_at,
            )

        # Revoke any previous ACTIVE license — a customer holding two
        # ACTIVE licenses breaks scalar_one_or_none lookups downstream.
        prev = db.execute(
            select(EntitlementLicense).where(
                EntitlementLicense.customer_id == customer_id,
                EntitlementLicense.status == LicenseStatus.ACTIVE.value,
                EntitlementLicense.id != license.id,
            )
        ).scalars().all()
        for old_lic in prev:
            old_lic.status = LicenseStatus.REVOKED.value
            db.flush()

        # Reassign the license
        license.customer_id = customer_id
        license.entitlement_id = entitlement.id

        # Re-sign the license with updated customer
        signer = LicenseSigner()
        license.signature = signer.sign(_build_license_payload(license))
        license.last_refreshed_at = _utcnow()

        db.flush()

        # Audit: license reassigned to new customer
        audit = AuditLog(
            action="customer.license.redeem.transfer",
            entity_type="license",
            entity_id=str(license.id),
            description=f"License {key} transferred from {old_customer_id} to {customer_id}",
            performed_by=customer_id,
            license_id=license.id,
            metadata_={
                "license_key": key,
                "old_customer_id": old_customer_id,
                "new_customer_id": customer_id,
                "redeemed": True,
            },
        )
        db.add(audit)

        log.info(
            "License redeemed: key=%s, old_customer=%s, new_customer=%s",
            key[:8] + "...", old_customer_id, customer_id,
        )

        result = _to_customer_dict(license)
        result["product_code"] = product.internal_code
        result["product_name"] = _normalize_product_name(product.internal_code, product.name)
        return {"license": result, "redeemed": True}

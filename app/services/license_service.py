"""License service layer — core business logic for the License API.

This module implements activation, validation, deactivation, and refresh
operations. No payment, email, or desktop-integration logic is included.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func as sa_func, select
from sqlalchemy.orm import Session

from app.models.activation import Activation
from app.models.audit_log import AuditLog
from app.models.device import Device
from app.models.license import License
from app.models.license_plan import LicensePlan
from app.models.product import Product
from app.models.user import User
from app.schemas.license import (
    ActivateResponse,
    DeactivateResponse,
    RefreshResponse,
    ValidateResponse,
)

# ── Constants ────────────────────────────────────────────────

GRACE_PERIOD_DAYS: int = 7


def _parse_version(version: str) -> tuple[int, ...]:
    """Parse a version string like '1.2.3' into a comparable tuple."""
    parts = []
    for part in version.split("."):
        try:
            parts.append(int(part))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def _check_version_compliance(product: Product, app_version: str | None) -> tuple[str | None, bool]:
    """Check app version against product minimum and force-upgrade versions.

    Returns (warning_message, force_upgrade).
    """
    if app_version is None or not app_version.strip():
        return None, False

    app_ver = _parse_version(app_version)

    # Check force upgrade version
    if product.force_upgrade_version:
        force_ver = _parse_version(product.force_upgrade_version)
        if app_ver < force_ver:
            return (
                f"Your version ({app_version}) is below the required version ({product.force_upgrade_version}). Please upgrade immediately.",
                True,
            )

    # Check minimum version
    if product.minimum_version:
        min_ver = _parse_version(product.minimum_version)
        if app_ver < min_ver:
            return (
                f"Your version ({app_version}) is below the minimum supported version ({product.minimum_version}). Please upgrade.",
                True,
            )

    # Check latest version (warning only)
    if product.latest_version:
        latest_ver = _parse_version(product.latest_version)
        if app_ver < latest_ver:
            return (
                f"A newer version is available ({product.latest_version}). Consider upgrading.",
                False,
            )

    return None, False


# ── Helpers ──────────────────────────────────────────────────


def _count_active_devices(session: Session, license_: License) -> int:
    """Count devices with status 'active' for the given license."""
    result = session.execute(
        select(sa_func.count())
        .select_from(Device)
        .where(Device.license_id == license_.id, Device.status == "active")
    )
    return result.scalar_one()


def _compute_expiry(activation_date: datetime, plan: LicensePlan) -> datetime | None:
    """Compute the expiry date based on the plan duration."""
    if plan.duration_days is None:
        return None
    return activation_date + timedelta(days=plan.duration_days)


def _compute_grace(expiry: datetime | None) -> datetime | None:
    """Compute the grace-period expiry."""
    if expiry is None:
        return None
    return expiry + timedelta(days=GRACE_PERIOD_DAYS)


def _ensure_aware(dt: datetime) -> datetime:
    """Ensure a datetime is timezone-aware (assume UTC if naive)."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _is_expired(license_: License) -> bool:
    """Check whether the license has passed its expiry date."""
    if license_.expiry_date is None:
        return False
    return datetime.now(timezone.utc) > _ensure_aware(license_.expiry_date)


def _is_grace_expired(license_: License) -> bool:
    """Check whether the license has passed its grace period."""
    if license_.grace_expiry is None:
        return False
    return datetime.now(timezone.utc) > _ensure_aware(license_.grace_expiry)


def _create_audit_log(
    session: Session,
    *,
    action: str,
    license_: License | None,
    device: Device | None,
    user: User | None,
    description: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Insert an audit log entry."""
    log = AuditLog(
        action=action,
        entity_type="license" if license_ else None,
        entity_id=str(license_.id) if license_ else None,
        description=description,
        performed_by=user.id if user else None,
        license_id=license_.id if license_ else None,
        device_id=device.id if device else None,
        metadata_=metadata or {},
    )
    session.add(log)


# ── Activate ────────────────────────────────────────────────


def activate_license(
    session: Session,
    *,
    email: str,
    license_key: str,
    device_fingerprint: str,
    device_name: str | None = None,
    app_version: str | None = None,
    windows_version: str | None = None,
    product_code: str | None = None,
) -> ActivateResponse:
    """Activate a license for a device.

    Raises HTTPException with meaningful status codes on failure.
    """
    from fastapi import HTTPException

    # 1. Find the license
    license_ = session.execute(
        select(License).where(License.license_key == license_key)
    ).scalar_one_or_none()

    if license_ is None:
        _create_audit_log(
            session,
            action="license.activate.failed",
            license_=None,
            device=None,
            user=None,
            description=f"Activation failed — invalid key: {license_key}",
            metadata={"license_key": license_key, "device_fingerprint": device_fingerprint},
        )
        session.commit()
        raise HTTPException(
            status_code=404,
            detail={"detail": "License not found", "error_code": "LICENSE_NOT_FOUND"},
        )

    # 2. Check email matches
    if license_.user.email != email:
        _create_audit_log(
            session,
            action="license.activate.failed",
            license_=license_,
            device=None,
            user=license_.user,
            description=f"Activation failed — email mismatch for key {license_key}",
            metadata={"provided_email": email, "expected_email": license_.user.email},
        )
        session.commit()
        raise HTTPException(
            status_code=403,
            detail={"detail": "Email does not match license owner", "error_code": "EMAIL_MISMATCH"},
        )

    # 3. Check license status
    if license_.status == "revoked":
        _create_audit_log(
            session,
            action="license.activate.failed",
            license_=license_,
            device=None,
            user=license_.user,
            description="Activation failed — license revoked",
        )
        session.commit()
        raise HTTPException(
            status_code=403,
            detail={"detail": "License has been revoked", "error_code": "LICENSE_REVOKED"},
        )

    if _is_grace_expired(license_) or (_is_expired(license_) and license_.grace_expiry is None):
        license_.status = "expired"
        _create_audit_log(
            session,
            action="license.activate.failed",
            license_=license_,
            device=None,
            user=license_.user,
            description="Activation failed — license expired",
        )
        session.commit()
        raise HTTPException(
            status_code=403,
            detail={"detail": "License has expired", "error_code": "LICENSE_EXPIRED"},
        )

    # 3b. Check product code matches (if provided and license has a product)
    version_warning: str | None = None
    force_upgrade = False

    if product_code is not None and license_.product_id is not None:
        product = session.get(Product, license_.product_id)
        if product is None or product.internal_code != product_code:
            _create_audit_log(
                session,
                action="license.activate.failed",
                license_=license_,
                device=None,
                user=license_.user,
                description=f"Activation failed — product mismatch: expected '{product.internal_code if product else 'None'}', got '{product_code}'",
                metadata={"expected_product": product.internal_code if product else None, "provided_product_code": product_code},
            )
            session.commit()
            raise HTTPException(
                status_code=403,
                detail={"detail": "License does not belong to the requested product", "error_code": "PRODUCT_MISMATCH"},
            )

        # Check product status
        if product.status == "retired":
            _create_audit_log(
                session,
                action="license.activate.failed",
                license_=license_,
                device=None,
                user=license_.user,
                description=f"Activation failed — product '{product.name}' is retired",
            )
            session.commit()
            raise HTTPException(
                status_code=403,
                detail={"detail": f"Product '{product.name}' is retired", "error_code": "PRODUCT_RETIRED"},
            )

        # Check version compliance
        version_warning, force_upgrade = _check_version_compliance(product, app_version)
        if force_upgrade:
            _create_audit_log(
                session,
                action="license.activate.failed",
                license_=license_,
                device=None,
                user=license_.user,
                description=f"Activation blocked — app version {app_version} below required version",
                metadata={"app_version": app_version, "force_upgrade_version": product.force_upgrade_version, "minimum_version": product.minimum_version},
            )
            session.commit()
            raise HTTPException(
                status_code=426,
                detail={"detail": version_warning, "error_code": "FORCE_UPGRADE_REQUIRED"},
            )

    # 4. Check plan is active
    if not license_.plan.is_active:
        _create_audit_log(
            session,
            action="license.activate.failed",
            license_=license_,
            device=None,
            user=license_.user,
            description="Activation failed — plan inactive",
        )
        session.commit()
        raise HTTPException(
            status_code=403,
            detail={"detail": "License plan is no longer active", "error_code": "PLAN_INACTIVE"},
        )

    # 5. Check / create device
    device = session.execute(
        select(Device).where(Device.device_fingerprint == device_fingerprint)
    ).scalar_one_or_none()

    if device is not None and device.license_id != license_.id:
        _create_audit_log(
            session,
            action="license.activate.failed",
            license_=license_,
            device=device,
            user=license_.user,
            description="Activation failed — device bound to another license",
        )
        session.commit()
        raise HTTPException(
            status_code=403,
            detail={"detail": "Device is bound to another license", "error_code": "WRONG_DEVICE"},
        )

    if device is not None and device.status == "active":
        # Already activated — idempotent success
        remaining = license_.plan.max_devices - _count_active_devices(session, license_)
        _create_audit_log(
            session,
            action="license.activate.duplicate",
            license_=license_,
            device=device,
            user=license_.user,
            description="Duplicate activation — device already active",
        )
        session.commit()
        return ActivateResponse(
            license_status=license_.status,
            edition=license_.plan.name,
            expiry=license_.expiry_date,
            grace_expiry=license_.grace_expiry,
            remaining_devices=max(remaining, 0),
            activation_success=True,
        )

    # 6. Check max devices
    active_count = _count_active_devices(session, license_)
    if device is None and active_count >= license_.plan.max_devices:
        _create_audit_log(
            session,
            action="license.activate.failed",
            license_=license_,
            device=None,
            user=license_.user,
            description=f"Activation failed — max devices reached ({active_count}/{license_.plan.max_devices})",
        )
        session.commit()
        raise HTTPException(
            status_code=409,
            detail={
                "detail": f"Maximum devices reached ({license_.plan.max_devices})",
                "error_code": "MAX_DEVICES_REACHED",
            },
        )

    # 7. Create or reactivate device
    now = datetime.now(timezone.utc)

    if device is None:
        device = Device(
            license_id=license_.id,
            device_fingerprint=device_fingerprint,
            device_name=device_name,
            windows_version=windows_version,
            app_version=app_version,
            activated_at=now,
            last_seen=now,
            status="active",
        )
        session.add(device)
        session.flush()
    else:
        device.status = "active"
        device.activated_at = now
        device.last_seen = now
        if device_name:
            device.device_name = device_name
        if windows_version:
            device.windows_version = windows_version
        if app_version:
            device.app_version = app_version

    # 8. Create activation record
    activation = Activation(
        license_id=license_.id,
        device_id=device.id,
        status="active",
    )
    session.add(activation)

    # 9. Update license
    if license_.activation_date is None:
        license_.activation_date = now
        license_.expiry_date = _compute_expiry(now, license_.plan)
        license_.grace_expiry = _compute_grace(license_.expiry_date)

    license_.status = "active"
    device.last_seen = now

    remaining = license_.plan.max_devices - _count_active_devices(session, license_)

    _create_audit_log(
        session,
        action="license.activate.success",
        license_=license_,
        device=device,
        user=license_.user,
        description=f"License activated on device {device_fingerprint}",
        metadata={
            "device_name": device_name,
            "app_version": app_version,
            "windows_version": windows_version,
        },
    )
    session.commit()

    return ActivateResponse(
        license_status=license_.status,
        edition=license_.plan.name,
        expiry=license_.expiry_date,
        grace_expiry=license_.grace_expiry,
        remaining_devices=max(remaining, 0),
        activation_success=True,
        version_warning=version_warning,
        force_upgrade=force_upgrade,
    )


# ── Validate ────────────────────────────────────────────────


def validate_license(
    session: Session,
    *,
    license_key: str,
    device_fingerprint: str,
    product_code: str | None = None,
    app_version: str | None = None,
) -> ValidateResponse:
    """Validate a license for a specific device.

    Raises HTTPException on failure.
    """
    from fastapi import HTTPException

    license_ = session.execute(
        select(License).where(License.license_key == license_key)
    ).scalar_one_or_none()

    if license_ is None:
        _create_audit_log(
            session,
            action="license.validate.failed",
            license_=None,
            device=None,
            user=None,
            description=f"Validation failed — invalid key: {license_key}",
            metadata={"license_key": license_key, "device_fingerprint": device_fingerprint},
        )
        session.commit()
        raise HTTPException(
            status_code=404,
            detail={"detail": "License not found", "error_code": "LICENSE_NOT_FOUND"},
        )

    device = session.execute(
        select(Device).where(Device.device_fingerprint == device_fingerprint)
    ).scalar_one_or_none()

    if device is None or device.license_id != license_.id:
        _create_audit_log(
            session,
            action="license.validate.failed",
            license_=license_,
            device=device,
            user=license_.user,
            description="Validation failed — device not registered to this license",
        )
        session.commit()
        raise HTTPException(
            status_code=403,
            detail={"detail": "Device is not registered to this license", "error_code": "WRONG_DEVICE"},
        )

    if license_.status == "revoked":
        _create_audit_log(
            session,
            action="license.validate.failed",
            license_=license_,
            device=device,
            user=license_.user,
            description="Validation failed — license revoked",
        )
        session.commit()
        raise HTTPException(
            status_code=403,
            detail={"detail": "License has been revoked", "error_code": "LICENSE_REVOKED"},
        )

    if _is_grace_expired(license_) or (_is_expired(license_) and license_.grace_expiry is None):
        license_.status = "expired"
        _create_audit_log(
            session,
            action="license.validate.failed",
            license_=license_,
            device=device,
            user=license_.user,
            description="Validation failed — license expired",
        )
        session.commit()
        raise HTTPException(
            status_code=403,
            detail={"detail": "License has expired", "error_code": "LICENSE_EXPIRED"},
        )

    # Check product code if provided and license has a product
    version_warning: str | None = None
    force_upgrade = False

    if product_code is not None and license_.product_id is not None:
        product = session.get(Product, license_.product_id)
        if product is None or product.internal_code != product_code:
            _create_audit_log(
                session,
                action="license.validate.failed",
                license_=license_,
                device=device,
                user=license_.user,
                description=f"Validation failed — product mismatch",
                metadata={"provided_product_code": product_code},
            )
            session.commit()
            raise HTTPException(
                status_code=403,
                detail={"detail": "License does not belong to the requested product", "error_code": "PRODUCT_MISMATCH"},
            )

        # Check version compliance
        version_warning, force_upgrade = _check_version_compliance(product, app_version)
        if force_upgrade:
            _create_audit_log(
                session,
                action="license.validate.failed",
                license_=license_,
                device=device,
                user=license_.user,
                description=f"Validation blocked — app version {app_version} below required version",
                metadata={"app_version": app_version},
            )
            session.commit()
            raise HTTPException(
                status_code=426,
                detail={"detail": version_warning, "error_code": "FORCE_UPGRADE_REQUIRED"},
            )

    # Update last_seen
    device.last_seen = datetime.now(timezone.utc)

    valid = license_.status == "active" and not _is_expired(license_)

    _create_audit_log(
        session,
        action="license.validate.success",
        license_=license_,
        device=device,
        user=license_.user,
        description=f"License validated for device {device_fingerprint}",
        metadata={"valid": valid},
    )
    session.commit()

    return ValidateResponse(
        valid=valid,
        edition=license_.plan.name,
        status=license_.status,
        expiry=license_.expiry_date,
        grace=license_.grace_expiry,
        version_warning=version_warning,
        force_upgrade=force_upgrade,
    )


# ── Deactivate ──────────────────────────────────────────────


def deactivate_license(
    session: Session,
    *,
    license_key: str,
    device_fingerprint: str,
) -> DeactivateResponse:
    """Deactivate a specific device from a license.

    Raises HTTPException on failure.
    """
    from fastapi import HTTPException

    license_ = session.execute(
        select(License).where(License.license_key == license_key)
    ).scalar_one_or_none()

    if license_ is None:
        _create_audit_log(
            session,
            action="license.deactivate.failed",
            license_=None,
            device=None,
            user=None,
            description=f"Deactivation failed — invalid key: {license_key}",
            metadata={"license_key": license_key, "device_fingerprint": device_fingerprint},
        )
        session.commit()
        raise HTTPException(
            status_code=404,
            detail={"detail": "License not found", "error_code": "LICENSE_NOT_FOUND"},
        )

    device = session.execute(
        select(Device).where(Device.device_fingerprint == device_fingerprint)
    ).scalar_one_or_none()

    if device is None or device.license_id != license_.id:
        _create_audit_log(
            session,
            action="license.deactivate.failed",
            license_=license_,
            device=device,
            user=license_.user,
            description="Deactivation failed — device not found on this license",
        )
        session.commit()
        raise HTTPException(
            status_code=404,
            detail={"detail": "Device not found on this license", "error_code": "DEVICE_NOT_FOUND"},
        )

    # Deactivate the device
    device.status = "inactive"

    # Deactivate any active activation records for this device+license
    for activation in device.activations:
        if activation.status == "active":
            activation.status = "inactive"
            activation.deactivated_at = datetime.now(timezone.utc)

    # Flush so the device status change is visible to the count query below
    # (SessionLocal has autoflush=False, so we must flush manually)
    session.flush()

    # If no more active devices, set license to inactive
    if _count_active_devices(session, license_) == 0:
        license_.status = "inactive"

    _create_audit_log(
        session,
        action="license.deactivate.success",
        license_=license_,
        device=device,
        user=license_.user,
        description=f"Device {device_fingerprint} deactivated from license {license_key}",
    )
    session.commit()

    return DeactivateResponse(
        success=True,
        message="Device deactivated successfully",
    )


# ── Refresh ─────────────────────────────────────────────────


def refresh_license(
    session: Session,
    *,
    license_key: str,
    device_fingerprint: str,
) -> RefreshResponse:
    """Return the latest license information for a device.

    Raises HTTPException on failure.
    """
    from fastapi import HTTPException

    license_ = session.execute(
        select(License).where(License.license_key == license_key)
    ).scalar_one_or_none()

    if license_ is None:
        _create_audit_log(
            session,
            action="license.refresh.failed",
            license_=None,
            device=None,
            user=None,
            description=f"Refresh failed — invalid key: {license_key}",
            metadata={"license_key": license_key, "device_fingerprint": device_fingerprint},
        )
        session.commit()
        raise HTTPException(
            status_code=404,
            detail={"detail": "License not found", "error_code": "LICENSE_NOT_FOUND"},
        )

    device = session.execute(
        select(Device).where(Device.device_fingerprint == device_fingerprint)
    ).scalar_one_or_none()

    if device is None or device.license_id != license_.id:
        _create_audit_log(
            session,
            action="license.refresh.failed",
            license_=license_,
            device=device,
            user=license_.user,
            description="Refresh failed — device not registered to this license",
        )
        session.commit()
        raise HTTPException(
            status_code=403,
            detail={"detail": "Device is not registered to this license", "error_code": "WRONG_DEVICE"},
        )

    # Update last_seen
    device.last_seen = datetime.now(timezone.utc)

    # Auto-expire if past grace
    if _is_grace_expired(license_) or (_is_expired(license_) and license_.grace_expiry is None):
        license_.status = "expired"

    active_count = _count_active_devices(session, license_)
    remaining = license_.plan.max_devices - active_count

    _create_audit_log(
        session,
        action="license.refresh.success",
        license_=license_,
        device=device,
        user=license_.user,
        description=f"License refreshed for device {device_fingerprint}",
    )
    session.commit()

    return RefreshResponse(
        license_status=license_.status,
        edition=license_.plan.name,
        expiry=license_.expiry_date,
        grace_expiry=license_.grace_expiry,
        max_devices=license_.plan.max_devices,
        active_devices=active_count,
        remaining_devices=max(remaining, 0),
    )

"""Device service layer — registration, heartbeat, removal, limit enforcement.

Business Rules:
    - All customers (FREE and PROFESSIONAL) can register devices.
    - For PROFESSIONAL customers, device limit is enforced server-side
      using the product's max_devices setting.
    - For FREE customers, device limit is 1 (single device tracking).
    - If a device with the same fingerprint already exists, it is reactivated
      (no new record is created) and last_seen is updated.
    - Heartbeat updates last_seen and optional metadata (app_version, windows_version).
    - Removing a device sets status to 'deactivated' (soft delete) — the record
      is retained for audit purposes.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.models.device import Device
from app.models.device_tombstone import DeviceTombstone
from app.models.entitlement_license import EntitlementLicense, LicenseStatus
from app.models.product import Product

log = logging.getLogger("avs_license_server.device")


def _utcnow() -> datetime:
    return datetime.now(dt_timezone.utc)


def is_device_blocked(db: Session, device_fingerprint: str) -> bool:
    """True if this fingerprint was admin-removed and must not re-register."""
    return db.execute(
        select(DeviceTombstone.id).where(
            DeviceTombstone.device_fingerprint == device_fingerprint
        )
    ).scalar_one_or_none() is not None


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=dt_timezone.utc)
    return dt.isoformat()


def _to_dict(device: Device) -> dict[str, Any]:
    """Convert a Device model to a dict for API responses."""
    license_key = device.license.license_key if device.license else None
    return {
        "id": str(device.id),
        "device_fingerprint": device.device_fingerprint,
        "mac_address": device.mac_address,
        "device_name": device.device_name,
        "status": device.status,
        "edition": device.edition,
        "activated_at": _iso(device.activated_at),
        "installed_at": _iso(device.installed_at),
        "uninstalled_at": _iso(device.uninstalled_at),
        "last_seen": _iso(device.last_seen),
        "app_version": device.app_version,
        "windows_version": device.windows_version,
        "license_id": device.license_id,
        "license_key": license_key,
        "uninstall_token": device.uninstall_token,
    }


def _get_active_license(db: Session, customer_id: str) -> EntitlementLicense | None:
    """Find the customer's first active license (oldest key wins)."""
    return db.execute(
        select(EntitlementLicense).where(
            EntitlementLicense.customer_id == customer_id,
            EntitlementLicense.status == LicenseStatus.ACTIVE.value,
        ).order_by(EntitlementLicense.created_at.asc())
    ).scalar_one_or_none()


def _get_active_licenses(db: Session, customer_id: str) -> list[EntitlementLicense]:
    """All of the customer's active licenses (multi-seat purchases → N keys)."""
    return list(db.execute(
        select(EntitlementLicense).where(
            EntitlementLicense.customer_id == customer_id,
            EntitlementLicense.status == LicenseStatus.ACTIVE.value,
        ).order_by(EntitlementLicense.created_at.asc())
    ).scalars().all())


def _find_license_by_key(
    db: Session, customer_id: str, license_key: str
) -> EntitlementLicense | None:
    """Find an active license by key belonging to the customer."""
    return db.execute(
        select(EntitlementLicense).where(
            EntitlementLicense.customer_id == customer_id,
            EntitlementLicense.license_key == license_key.strip().upper(),
            EntitlementLicense.status == LicenseStatus.ACTIVE.value,
        )
    ).scalar_one_or_none()


def _get_device_limit(db: Session, license: EntitlementLicense) -> int:
    """Get the device limit for the license.

    One key per purchase — the same key activates up to N PCs where
    N = the entitlement's purchased seat_count (max 5). Falls back to
    the product's max_devices → the global 'default_activation_limit'.
    """
    # Per-purchase seats (set from Stripe checkout quantity)
    if license.entitlement_id is not None:
        from app.models.customer_entitlement import CustomerEntitlement
        entitlement = db.get(CustomerEntitlement, license.entitlement_id)
        if entitlement is not None and entitlement.seat_count and entitlement.seat_count > 0:
            return entitlement.seat_count

    product = db.get(Product, license.product_id)
    if product is not None and product.max_devices is not None and product.max_devices > 0:
        return product.max_devices

    # Fall back to global setting
    from app.models.setting import Setting
    setting = db.execute(
        select(Setting).where(
            Setting.category == "license_defaults",
            Setting.key == "default_activation_limit",
        )
    ).scalar_one_or_none()
    if setting is not None:
        try:
            return int(setting.value)
        except (ValueError, TypeError):
            pass
    return 1


def get_customer_devices(db: Session, customer_id: str) -> list[dict[str, Any]]:
    """List all devices for a customer (by customer_id, not just license)."""
    from sqlalchemy.orm import selectinload
    devices = db.execute(
        select(Device)
        .where(Device.customer_id == customer_id)
        .order_by(Device.created_at.desc())
        .options(selectinload(Device.license))
    ).scalars().all()
    return [_to_dict(d) for d in devices]


def get_device_count(db: Session, license_id: int, *, active_only: bool = True) -> int:
    """Count devices for a license."""
    stmt = select(func.count()).select_from(Device).where(Device.license_id == license_id)
    if active_only:
        stmt = stmt.where(Device.status == "active")
    return db.execute(stmt).scalar_one()


def register_device(
    db: Session,
    customer_id: str,
    *,
    device_fingerprint: str,
    license_key: str | None = None,
    mac_address: str | None = None,
    device_name: str | None = None,
    windows_version: str | None = None,
    app_version: str | None = None,
    ip: str | None = None,
    allow_reactivate: bool = False,
) -> dict[str, Any]:
    """Register a device for a customer.

    Works for both FREE and PROFESSIONAL customers:
    - PROFESSIONAL: device is linked to the customer's license key —
      the one supplied via ``license_key`` (validated) or the active
      license. The same key activates up to seat_count devices.
    - FREE: device is linked to the customer_id only, limit is 1.

    Reactivation rules for existing devices:
    - ``disabled`` / ``force_logged_out`` (admin actions) never
      auto-reactivate — an admin must re-enable the device.
    - ``deactivated`` / ``uninstalled`` (user removed it) only
      reactivate when ``allow_reactivate=True`` — i.e. a fresh
      credential check via desktop auth, not a passive sync.
    - ``inactive`` (stale heartbeat) always reactivates.

    Returns:
        Dict with 'device' and 'license_key' (license_key is None for FREE).

    Raises:
        ValueError: If the license key is invalid, the device limit is
            reached (PROFESSIONAL only), or the device is blocked from
            reactivating.
    """
    if license_key:
        license = _find_license_by_key(db, customer_id, license_key)
        if license is None:
            raise ValueError("License key not found or not active for this account.")
    else:
        license = _get_active_license(db, customer_id)

    # Tombstoned fingerprints never re-register — admin removal is a
    # ban, not a soft delete. Applies even on fresh credentials; an
    # admin must clear the tombstone to unblock.
    if is_device_blocked(db, device_fingerprint):
        raise ValueError(
            "This device was removed by an administrator and cannot be "
            "re-registered. Contact support if you believe this is a mistake."
        )

    # Check if device already exists (by fingerprint)
    existing = db.execute(
        select(Device).where(Device.device_fingerprint == device_fingerprint)
    ).scalar_one_or_none()

    now = _utcnow()

    if existing is not None:
        # Device already registered — verify ownership, reactivate if needed
        if existing.customer_id is not None and existing.customer_id != customer_id:
            # A fresh login can move a device to the new account. This is
            # what makes "log in as a different user on this PC" update the
            # admin view: the old customer loses the active device and the
            # new customer gains it.
            if not allow_reactivate:
                raise ValueError("Device fingerprint is already registered to a different customer.")
            if existing.status in ("disabled", "force_logged_out"):
                raise ValueError(
                    "This device was disabled by an administrator. "
                    "Contact support if you believe this is a mistake."
                )
            # Enforce the target customer's device limit before moving
            if license is not None:
                if existing.license_id != license.id:
                    limit = _get_device_limit(db, license)
                    if get_device_count(db, license.id, active_only=True) >= limit:
                        raise ValueError(
                            f"Device limit reached ({limit}/{limit}). "
                            "Remove a device first or purchase another license."
                        )
            else:
                free_count = db.execute(
                    select(func.count()).select_from(Device).where(
                        Device.customer_id == customer_id,
                        Device.status == "active",
                        Device.id != existing.id,
                    )
                ).scalar_one()
                if free_count >= 1:
                    raise ValueError(
                        "Device limit reached (1/1). "
                        "Please deactivate your existing device before registering a new one."
                    )
            existing.customer_id = customer_id
            existing.license_id = license.id if license is not None else None

        # Rebind to the active license when the stored binding is stale
        # (e.g. previous key was revoked) — counts against the seat limit
        if license is not None and existing.license_id != license.id:
            if existing.status == "active":
                limit = _get_device_limit(db, license)
                if get_device_count(db, license.id, active_only=True) >= limit:
                    raise ValueError(
                        f"Device limit reached ({limit}/{limit}). "
                        "Remove a device first or purchase another license."
                    )
            existing.license_id = license.id

        if existing.status != "active":
            # Admin-disabled devices never come back on their own —
            # this is what makes remote sign-out stick.
            if existing.status in ("disabled", "force_logged_out"):
                raise ValueError(
                    "This device was disabled by an administrator. "
                    "Contact support if you believe this is a mistake."
                )
            # User-removed devices only return on a fresh login, not a
            # passive sync — otherwise portal removal is meaningless.
            if existing.status in ("deactivated", "uninstalled") and not allow_reactivate:
                raise ValueError(
                    "This device was removed from your account. "
                    "Sign in again to re-register it."
                )
            # Reactivating consumes a seat — enforce the limit
            if license is not None:
                limit = _get_device_limit(db, license)
                if get_device_count(db, license.id, active_only=True) >= limit:
                    raise ValueError(
                        f"Device limit reached ({limit}/{limit}). "
                        "Remove a device first or purchase another license."
                    )
            else:
                free_count = db.execute(
                    select(func.count()).select_from(Device).where(
                        Device.customer_id == customer_id,
                        Device.status == "active",
                        Device.id != existing.id,
                    )
                ).scalar_one()
                if free_count >= 1:
                    raise ValueError(
                        "Device limit reached (1/1). "
                        "Please deactivate your existing device before registering a new one."
                    )
            existing.status = "active"
        existing.last_seen = now
        existing.activated_at = existing.activated_at or now
        existing.installed_at = existing.installed_at or now
        existing.uninstalled_at = None
        existing.edition = "PROFESSIONAL" if license is not None else "FREE"
        if existing.uninstall_token is None:
            existing.uninstall_token = secrets.token_urlsafe(32)
        if ip:
            existing.last_seen_ip = ip
            existing.activation_ip = existing.activation_ip or ip
        # Update customer_id if it was NULL (migrated from license-only)
        if existing.customer_id is None:
            existing.customer_id = customer_id
        if device_name is not None:
            existing.device_name = device_name
        if mac_address is not None:
            existing.mac_address = mac_address
        if windows_version is not None:
            existing.windows_version = windows_version
        if app_version is not None:
            existing.app_version = app_version
        db.flush()
        log.info("Device re-registered: fingerprint=%s, customer=%s", device_fingerprint, customer_id)
        return {"device": _to_dict(existing), "license_key": license.license_key if license else None}

    # New device — check limit. Lock the license row first so parallel
    # activations can't both pass the count check and oversell the seats.
    if license is not None:
        db.execute(
            select(EntitlementLicense)
            .where(EntitlementLicense.id == license.id)
            .with_for_update()
        )
        limit = _get_device_limit(db, license)
        active_count = get_device_count(db, license.id, active_only=True)
        if active_count >= limit:
            raise ValueError(
                f"Device limit reached ({active_count}/{limit}). "
                f"Remove a device first or purchase another license."
            )
    else:
        # FREE customer — limit to 1 device
        free_count = db.execute(
            select(func.count()).select_from(Device).where(
                Device.customer_id == customer_id,
                Device.status == "active",
            )
        ).scalar_one()
        if free_count >= 1:
            raise ValueError(
                "Device limit reached (1/1). "
                "Please deactivate your existing device before registering a new one."
            )

    device = Device(
        customer_id=customer_id,
        license_id=license.id if license else None,
        device_fingerprint=device_fingerprint,
        mac_address=mac_address,
        device_name=device_name,
        windows_version=windows_version,
        app_version=app_version,
        edition="PROFESSIONAL" if license is not None else "FREE",
        activated_at=now,
        installed_at=now,
        uninstalled_at=None,
        last_seen=now,
        activation_ip=ip,
        last_seen_ip=ip,
        status="active",
        uninstall_token=secrets.token_urlsafe(32),
    )
    db.add(device)
    db.flush()
    log.info("Device registered: fingerprint=%s, customer=%s, device=%s", device_fingerprint, customer_id, device.id)
    return {"device": _to_dict(device), "license_key": license.license_key if license else None}


def heartbeat(
    db: Session,
    customer_id: str,
    *,
    device_fingerprint: str,
    app_version: str | None = None,
    windows_version: str | None = None,
    ip: str | None = None,
) -> dict[str, Any]:
    """Update device last_seen and metadata.

    Raises:
        ValueError: If device not found or doesn't belong to the customer.
    """
    device = db.execute(
        select(Device).where(Device.device_fingerprint == device_fingerprint)
    ).scalar_one_or_none()

    if device is None:
        raise ValueError("Device not found.")

    # Verify ownership — check customer_id first, fall back to license
    if device.customer_id == customer_id:
        license = db.get(EntitlementLicense, device.license_id) if device.license_id else None
    elif device.license_id is not None:
        license = db.get(EntitlementLicense, device.license_id)
        if license is None or license.customer_id != customer_id:
            raise ValueError("Device does not belong to this customer.")
    else:
        raise ValueError("Device does not belong to this customer.")

    now = _utcnow()
    device.last_seen = now
    if ip:
        device.last_seen_ip = ip
    if app_version is not None:
        device.app_version = app_version
    if windows_version is not None:
        device.windows_version = windows_version
    db.flush()

    license_status = license.status if license else None
    return {
        "device_id": str(device.id),
        "status": device.status,
        "last_seen": _iso(device.last_seen),
        "license_status": license_status,
    }


def remove_device(
    db: Session,
    customer_id: str,
    device_id: str,
) -> dict[str, Any]:
    """Remove (deactivate) a device.

    Sets status to 'deactivated' — the record is retained for audit.

    Raises:
        ValueError: If device not found or doesn't belong to the customer.
    """
    import uuid as _uuid

    try:
        dev_uuid = _uuid.UUID(device_id)
    except (ValueError, TypeError):
        raise ValueError("Invalid device ID format.")

    device = db.execute(
        select(Device).where(Device.id == dev_uuid)
    ).scalar_one_or_none()

    if device is None:
        raise ValueError("Device not found.")

    # Verify ownership — check customer_id first, fall back to license
    if device.customer_id != customer_id:
        if device.license_id is not None:
            license = db.get(EntitlementLicense, device.license_id)
            if license is None or license.customer_id != customer_id:
                raise ValueError("Device does not belong to this customer.")
        else:
            raise ValueError("Device does not belong to this customer.")

    device.status = "deactivated"
    db.flush()
    log.info("Device deactivated: device=%s, customer=%s", device_id, customer_id)
    return {"device_id": str(device.id), "status": device.status}


def mark_device_inactive(
    db: Session,
    customer_id: str,
    *,
    device_fingerprint: str,
) -> dict[str, Any]:
    """Mark a device as inactive on app logout.

    Called by the desktop app when the user signs out. Sets status to
    'inactive' — distinct from 'deactivated' (user-removed) so the device
    reactivates freely on the next login or sync without requiring
    ``allow_reactivate``.

    Raises:
        ValueError: If device not found or doesn't belong to the customer.
    """
    device = db.execute(
        select(Device).where(Device.device_fingerprint == device_fingerprint)
    ).scalar_one_or_none()

    if device is None:
        raise ValueError("Device not found.")

    # Verify ownership — check customer_id first, fall back to license
    if device.customer_id != customer_id:
        if device.license_id is not None:
            license = db.get(EntitlementLicense, device.license_id)
            if license is None or license.customer_id != customer_id:
                raise ValueError("Device does not belong to this customer.")
        else:
            raise ValueError("Device does not belong to this customer.")

    device.status = "inactive"
    device.last_seen = _utcnow()
    db.flush()
    log.info("Device marked inactive on logout: fingerprint=%s, customer=%s", device_fingerprint, customer_id)
    return {"device_id": str(device.id), "status": device.status}


def rename_device(
    db: Session,
    customer_id: str,
    device_id: str,
    new_name: str,
) -> dict[str, Any]:
    """Rename a device.

    Updates the device_name field. The device must belong to the customer.

    Raises:
        ValueError: If device not found or doesn't belong to the customer.
    """
    import uuid as _uuid

    try:
        dev_uuid = _uuid.UUID(device_id)
    except (ValueError, TypeError):
        raise ValueError("Invalid device ID format.")

    device = db.execute(
        select(Device).where(Device.id == dev_uuid)
    ).scalar_one_or_none()

    if device is None:
        raise ValueError("Device not found.")

    # Verify ownership — check customer_id first, fall back to license
    if device.customer_id != customer_id:
        if device.license_id is not None:
            license = db.get(EntitlementLicense, device.license_id)
            if license is None or license.customer_id != customer_id:
                raise ValueError("Device does not belong to this customer.")
        else:
            raise ValueError("Device does not belong to this customer.")

    device.device_name = new_name
    db.flush()
    log.info("Device renamed: device=%s, customer=%s, new_name=%s", device_id, customer_id, new_name)
    return _to_dict(device)


# ── Uninstall ───────────────────────────────────────────────


def uninstall_device(
    db: Session,
    customer_id: str,
    *,
    device_fingerprint: str,
) -> dict[str, Any]:
    """Mark a device as uninstalled.

    Called by the desktop app during the uninstall process.
    Sets status to 'uninstalled' — the record is retained for audit.

    Raises:
        ValueError: If device not found or doesn't belong to the customer.
    """
    device = db.execute(
        select(Device).where(Device.device_fingerprint == device_fingerprint)
    ).scalar_one_or_none()

    if device is None:
        raise ValueError("Device not found.")

    # Verify ownership
    if device.customer_id != customer_id:
        if device.license_id is not None:
            license = db.get(EntitlementLicense, device.license_id)
            if license is None or license.customer_id != customer_id:
                raise ValueError("Device does not belong to this customer.")
        else:
            raise ValueError("Device does not belong to this customer.")

    device.status = "uninstalled"
    device.uninstalled_at = _utcnow()
    db.flush()
    log.info("Device uninstalled: fingerprint=%s, customer=%s", device_fingerprint, customer_id)
    return {"device_id": str(device.id), "status": device.status}


def uninstall_device_public(
    db: Session,
    *,
    device_fingerprint: str,
    uninstall_token: str,
) -> dict[str, Any]:
    """Mark a device as uninstalled using its per-device uninstall token.

    This endpoint is called by the NSIS uninstaller, which does not have
    the customer's auth session. The ``uninstall_token`` is generated at
    registration and stored on the device by the app.

    Raises:
        ValueError: If device not found or token does not match.
    """
    device = db.execute(
        select(Device).where(Device.device_fingerprint == device_fingerprint)
    ).scalar_one_or_none()

    if device is None:
        raise ValueError("Device not found.")

    if (device.uninstall_token is None
            or not uninstall_token
            or not secrets.compare_digest(device.uninstall_token, uninstall_token)):
        raise ValueError("Invalid uninstall token.")

    device.status = "uninstalled"
    device.uninstalled_at = _utcnow()
    db.flush()
    log.info("Device uninstalled (public): fingerprint=%s", device_fingerprint)
    return {"device_id": str(device.id), "status": device.status}


# ── Auto-Inactive Detection ─────────────────────────────────


INACTIVE_THRESHOLD_DAYS = 7


def auto_mark_inactive_devices(db: Session) -> int:
    """Mark devices as 'inactive' if no heartbeat for INACTIVE_THRESHOLD_DAYS.

    Only affects devices currently 'active' — 'uninstalled' and 'deactivated'
    devices are left as-is.

    Returns the number of devices marked inactive.
    """
    threshold = _utcnow() - timedelta(days=INACTIVE_THRESHOLD_DAYS)
    stale_devices = db.execute(
        select(Device).where(
            Device.status == "active",
            Device.last_seen < threshold,
        )
    ).scalars().all()

    count = 0
    for device in stale_devices:
        device.status = "inactive"
        count += 1

    if count > 0:
        db.flush()
        log.info("Auto-marked %d devices as inactive (no heartbeat for %d+ days)", count, INACTIVE_THRESHOLD_DAYS)

    return count


def get_software_status(db: Session, customer_id: str) -> str:
    """Determine the software installation status for a customer.

    Returns one of:
        'installed'   — at least one active device
        'inactive'    — devices exist but none active (stale heartbeat)
        'uninstalled' — all devices are uninstalled
        'not_installed' — no devices registered
    """
    # Run auto-inactive check first
    auto_mark_inactive_devices(db)

    devices = db.execute(
        select(Device).where(Device.customer_id == customer_id)
    ).scalars().all()

    if not devices:
        return "not_installed"

    active = [d for d in devices if d.status == "active"]
    if active:
        return "installed"

    uninstalled = [d for d in devices if d.status == "uninstalled"]
    if uninstalled and len(uninstalled) == len(devices):
        return "uninstalled"

    return "inactive"

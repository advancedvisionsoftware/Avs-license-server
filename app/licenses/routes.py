"""Anonymous license-key endpoints used by the desktop SDK.

The desktop app activates with ``email + license_key + device_fingerprint``
— no account session. These routes bridge that contract onto the
account-scoped ``device_service`` logic so activation, validation, and
deactivation work against the same licenses/devices the portal manages.

Mounted at ``/api/licenses``.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.customer import device_service
from app.database.dependencies import get_db
from app.models.customer_account import CustomerAccount
from app.models.device import Device
from app.models.entitlement_license import EntitlementLicense, LicenseStatus
from app.models.setting import Setting
from app.utils.rate_limit import RateLimiter, client_key

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/licenses", tags=["Licenses"])

# Anonymous endpoints — brute-force protection on license-key guessing.
_license_limit = RateLimiter(max_requests=20, window_seconds=300)

_GRACE_SETTING_KEY = "default_offline_grace_period"
_GRACE_DEFAULT_DAYS = 7


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _err(status_code: int, error_code: str, message: str) -> None:
    raise HTTPException(status_code=status_code, detail={"error_code": error_code, "message": message})


def _offline_grace_days(db: Session) -> int:
    row = db.execute(
        select(Setting).where(Setting.key == _GRACE_SETTING_KEY)
    ).scalar_one_or_none()
    try:
        return max(0, int(row.value)) if row is not None and row.value else _GRACE_DEFAULT_DAYS
    except (TypeError, ValueError):
        return _GRACE_DEFAULT_DAYS


def _grace_expiry(license: EntitlementLicense, grace_days: int) -> datetime | None:
    return license.expires_at + timedelta(days=grace_days) if license.expires_at else None


def _is_expired(license: EntitlementLicense) -> bool:
    expiry = license.expires_at
    if expiry is None:
        return False
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    return expiry <= _utcnow()


def _find_license(db: Session, license_key: str) -> EntitlementLicense | None:
    return db.execute(
        select(EntitlementLicense).where(
            EntitlementLicense.license_key == license_key.strip().upper()
        )
    ).scalar_one_or_none()


def _find_device(db: Session, license_id: int, fingerprint: str) -> Device | None:
    return db.execute(
        select(Device).where(
            Device.license_id == license_id,
            Device.device_fingerprint == fingerprint,
        )
    ).scalar_one_or_none()


def _check_license_active(license: EntitlementLicense) -> None:
    if license.status in (LicenseStatus.REVOKED.value, LicenseStatus.SUSPENDED.value):
        _err(403, "LICENSE_REVOKED", "License has been revoked or suspended.")
    if license.status == LicenseStatus.EXPIRED.value or _is_expired(license):
        _err(403, "LICENSE_EXPIRED", "License has expired.")


class ActivateRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    license_key: str = Field(min_length=8, max_length=255)
    device_fingerprint: str = Field(min_length=8, max_length=255)
    device_name: str | None = Field(default=None, max_length=255)
    app_version: str | None = Field(default=None, max_length=50)
    windows_version: str | None = Field(default=None, max_length=100)
    product_code: str | None = Field(default=None, max_length=100)


class ValidateRequest(BaseModel):
    license_key: str = Field(min_length=8, max_length=255)
    device_fingerprint: str = Field(min_length=8, max_length=255)
    product_code: str | None = Field(default=None, max_length=100)
    app_version: str | None = Field(default=None, max_length=50)


class DeactivateRequest(BaseModel):
    license_key: str = Field(min_length=8, max_length=255)
    device_fingerprint: str = Field(min_length=8, max_length=255)
    email: str | None = Field(default=None, max_length=320)


@router.post("/activate")
def activate(body: ActivateRequest, request: Request, db: Session = Depends(get_db)):
    _license_limit.check(client_key(request))
    license = _find_license(db, body.license_key)
    if license is None:
        _err(404, "LICENSE_NOT_FOUND", "License key not found.")
    _check_license_active(license)

    account = db.get(CustomerAccount, license.customer_id)
    if account is None or account.email.strip().lower() != body.email.strip().lower():
        _err(403, "EMAIL_MISMATCH", "Email does not match the license owner.")

    client_ip = request.client.host if request.client else None
    try:
        device_service.register_device(
            db,
            account.id,
            device_fingerprint=body.device_fingerprint,
            license_key=license.license_key,
            device_name=body.device_name,
            windows_version=body.windows_version,
            app_version=body.app_version,
            ip=client_ip,
            allow_reactivate=True,
        )
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg or "not active" in msg:
            _err(404, "LICENSE_NOT_FOUND", msg)
        if "limit" in msg.lower() or "maximum" in msg.lower():
            _err(409, "MAX_DEVICES_REACHED", msg)
        _err(403, "WRONG_DEVICE", msg)
    # get_db() only closes the session — without an explicit commit the
    # device insert rolls back and every later /validate returns WRONG_DEVICE.
    db.commit()

    limit = device_service._get_device_limit(db, license)
    remaining = max(0, limit - device_service.get_device_count(db, license.id))
    return {
        "license_status": license.status,
        "edition": license.edition,
        "expiry": license.expires_at,
        "grace_expiry": _grace_expiry(license, _offline_grace_days(db)),
        "remaining_devices": remaining,
        "activation_success": True,
    }


@router.post("/validate")
def validate(body: ValidateRequest, request: Request, db: Session = Depends(get_db)):
    _license_limit.check(client_key(request))
    license = _find_license(db, body.license_key)
    if license is None:
        _err(404, "LICENSE_NOT_FOUND", "License key not found.")

    device = _find_device(db, license.id, body.device_fingerprint)
    if device is None:
        _err(403, "WRONG_DEVICE", "Device is not registered on this license.")
    if device.status != "active":
        _err(403, "DEVICE_NOT_FOUND", "Device is deactivated on this license.")

    device.last_seen = _utcnow()
    if request.client:
        device.last_seen_ip = request.client.host
    db.commit()

    expired = _is_expired(license)
    revoked = license.status in (LicenseStatus.REVOKED.value, LicenseStatus.SUSPENDED.value)
    grace = _grace_expiry(license, _offline_grace_days(db))
    in_grace = expired and grace is not None and grace > _utcnow()
    return {
        "valid": (not expired or in_grace) and not revoked
                 and license.status == LicenseStatus.ACTIVE.value,
        "edition": license.edition,
        "status": "EXPIRED" if expired and not in_grace else license.status,
        "expiry": license.expires_at,
        "grace": grace,
    }


@router.post("/deactivate")
def deactivate(body: DeactivateRequest, request: Request, db: Session = Depends(get_db)):
    _license_limit.check(client_key(request))
    license = _find_license(db, body.license_key)
    if license is None:
        _err(404, "LICENSE_NOT_FOUND", "License key not found.")

    # Ownership check — license keys are bearer-shared (emailed, shown in
    # UI) and fingerprints leak through other channels, so key+fingerprint
    # alone must not be enough to kill someone's seat. The request must
    # prove ownership via the account email bound to the license.
    if not body.email:
        _err(400, "EMAIL_REQUIRED", "email is required to deactivate a device.")
    owner_email = getattr(getattr(license, "customer", None), "email", None)
    if not owner_email or owner_email.lower() != body.email.strip().lower():
        _err(403, "EMAIL_MISMATCH", "Email does not match the license owner.")

    device = _find_device(db, license.id, body.device_fingerprint)
    if device is None or device.status != "active":
        _err(403, "DEVICE_NOT_FOUND", "Device not found on this license.")

    device.status = "deactivated"
    db.commit()
    return {"success": True, "message": "Device deactivated."}

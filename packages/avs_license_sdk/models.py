"""Data models for the AVS License SDK."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


class LicenseStatus(str, Enum):
    """License status values."""

    ACTIVE = "active"
    EXPIRED = "expired"
    SUSPENDED = "suspended"
    INVALID = "invalid"
    OFFLINE_GRACE = "offline_grace"
    VALIDATION_REQUIRED = "validation_required"


class LicenseInfo(BaseModel):
    """Local license data persisted by the SDK."""

    license_key: str
    email: str
    device_fingerprint: str
    device_name: str | None = None
    edition: str = ""
    status: str = "active"
    expiry: datetime | None = None
    grace_expiry: datetime | None = None
    max_devices: int = 0
    active_devices: int = 0
    remaining_devices: int = 0
    last_validated: datetime | None = None
    last_refreshed: datetime | None = None
    activation_success: bool = False

    def is_expired(self) -> bool:
        if self.expiry is None:
            return False
        now = datetime.now(timezone.utc)
        exp = self.expiry
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        return now > exp

    def is_grace_expired(self) -> bool:
        if self.grace_expiry is None:
            return False
        now = datetime.now(timezone.utc)
        grace = self.grace_expiry
        if grace.tzinfo is None:
            grace = grace.replace(tzinfo=timezone.utc)
        return now > grace

    def days_remaining(self) -> int | None:
        if self.expiry is None:
            return None
        now = datetime.now(timezone.utc)
        exp = self.expiry
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        delta = exp - now
        return max(0, delta.days)


class StatusResult(BaseModel):
    """Result of get_status() — a unified view of license state."""

    status: LicenseStatus
    edition: str = ""
    expiry: datetime | None = None
    grace_expiry: datetime | None = None
    days_remaining: int | None = None
    remaining_devices: int = 0
    last_validated: datetime | None = None
    is_offline: bool = False
    message: str = ""


class ActivateAPIResponse(BaseModel):
    """Response from POST /api/licenses/activate."""

    license_status: str
    edition: str
    expiry: datetime | None = None
    grace_expiry: datetime | None = None
    remaining_devices: int
    activation_success: bool


class ValidateAPIResponse(BaseModel):
    """Response from POST /api/licenses/validate."""

    valid: bool
    edition: str
    status: str
    expiry: datetime | None = None
    grace: datetime | None = None


class RefreshAPIResponse(BaseModel):
    """Response from POST /api/licenses/refresh."""

    license_status: str
    edition: str
    expiry: datetime | None = None
    grace_expiry: datetime | None = None
    max_devices: int
    active_devices: int
    remaining_devices: int


class DeactivateAPIResponse(BaseModel):
    """Response from POST /api/licenses/deactivate."""

    success: bool
    message: str


class UpdateMode(str, Enum):
    """Auto-update mode values."""

    AUTOMATIC = "automatic"
    NOTIFY_ONLY = "notify_only"
    MANUAL = "manual"
    DISABLED = "disabled"


class UpdateCheckResult(BaseModel):
    """Result of checking for updates via GET /api/update/check."""

    product_found: bool = True
    product_name: str | None = None
    update_available: bool = False
    force_update: bool = False
    force_upgrade: bool = False  # alias for backward compat
    latest_version: str | None = None
    current_version: str | None = None
    download_url: str | None = None
    sha256: str | None = None
    release_notes: str | None = None
    file_size: int | None = None
    channel: str | None = None
    architecture: str | None = None
    release_id: int | None = None

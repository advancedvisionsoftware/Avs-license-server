"""Pydantic schemas for the Desktop Sync API endpoints.

These schemas are used by the desktop application to synchronize
customer state, license data, devices, and feature flags with the server.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


# ── Sync Response ─────────────────────────────────────────────


class SyncCustomerInfo(BaseModel):
    """Customer info returned by the sync endpoint."""
    id: str
    email: str
    first_name: str
    last_name: str
    display_name: str | None = None
    account_status: str


class SyncSubscriptionInfo(BaseModel):
    """Subscription info returned by the sync endpoint."""
    plan: str
    status: str
    started_at: str | None = None
    expires_at: str | None = None


class SyncLicenseInfo(BaseModel):
    """License info returned by the sync endpoint (null for FREE customers)."""
    uuid: str
    license_key: str
    edition: str
    status: str
    activation_type: str
    issuance_type: str | None = None
    issued_at: str | None = None
    expires_at: str | None = None
    last_refreshed_at: str | None = None
    signature: str
    product_code: str | None = None
    product_name: str | None = None


class SyncDeviceInfo(BaseModel):
    """Device info returned by the sync endpoint."""
    id: str
    device_fingerprint: str
    mac_address: str | None = None
    device_name: str | None = None
    status: str
    edition: str = "FREE"
    activated_at: str | None = None
    installed_at: str | None = None
    uninstalled_at: str | None = None
    last_seen: str | None = None
    app_version: str | None = None
    windows_version: str | None = None
    license_id: int | None = None
    license_key: str | None = None
    uninstall_token: str | None = None


class SyncNotification(BaseModel):
    """An admin notification pushed to the desktop via sync."""
    id: int
    title: str
    body: str
    kind: str = "broadcast"
    action_url: str | None = None


class SyncResponse(BaseModel):
    """Full sync response returned by GET /api/customer/sync."""
    customer: SyncCustomerInfo
    subscription: SyncSubscriptionInfo
    license: SyncLicenseInfo | None = None
    licenses: list[SyncLicenseInfo] = []
    features: list[str]
    devices: list[SyncDeviceInfo]
    notifications: list[SyncNotification] = []
    server_time: str
    server_version: str | None = None


class NotificationAckRequest(BaseModel):
    """Request body for POST /api/customer/device/notifications/ack."""
    device_fingerprint: str
    notification_id: int
    action: str = "shown"  # shown | clicked | dismissed


# ── Desktop Auth ────────────────────────────────────────────


class DesktopAuthRequest(BaseModel):
    """Request body for POST /api/customer/desktop/auth.

    Same credentials as web login plus optional device identity. When
    ``device_fingerprint`` is supplied the server verifies the device is
    registered to the account — or registers it against a license key —
    so the app cannot be used on unidentified systems.
    """
    identifier: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1)
    totp_code: str | None = Field(None, description="6-digit authenticator code when the account has 2FA enabled")
    device_fingerprint: str | None = Field(None, description="Unique device fingerprint (e.g. HWID)")
    license_key: str | None = Field(None, description="License key to activate on this device")
    mac_address: str | None = None
    device_name: str | None = None
    windows_version: str | None = None
    app_version: str | None = None


# ── Device Registration ───────────────────────────────────────


class DeviceRegisterRequest(BaseModel):
    """Request body for POST /api/customer/device/register."""
    device_fingerprint: str = Field(..., description="Unique device fingerprint (e.g. HWID)")
    license_key: str | None = Field(None, description="License key to activate on this device (one key covers seat_count PCs)")
    mac_address: str | None = Field(None, description="Device MAC address")
    device_name: str | None = Field(None, description="Human-readable device name")
    windows_version: str | None = Field(None, description="Windows OS version")
    app_version: str | None = Field(None, description="Desktop app version")


class DeviceRegisterResponse(BaseModel):
    """Response for device registration."""
    device: SyncDeviceInfo
    license_key: str | None = None


# ── Device Heartbeat ──────────────────────────────────────────


class DeviceHeartbeatRequest(BaseModel):
    """Request body for POST /api/customer/device/heartbeat."""
    device_fingerprint: str = Field(..., description="Device fingerprint to update")
    app_version: str | None = Field(None, description="Current app version")
    windows_version: str | None = Field(None, description="Current Windows version")


class DeviceLogoutRequest(BaseModel):
    """Request body for POST /api/customer/device/logout."""
    device_fingerprint: str = Field(..., description="Device fingerprint signing out")


class DeviceUninstallRequest(BaseModel):
    """Request body for POST /api/customer/device/uninstall."""
    device_fingerprint: str = Field(..., description="Device fingerprint being uninstalled")


class DeviceUninstallPublicRequest(BaseModel):
    """Request body for POST /api/customer/device/uninstall-public."""
    device_fingerprint: str = Field(..., description="Device fingerprint being uninstalled")
    uninstall_token: str = Field(..., description="Per-device uninstall token")


class DeviceHeartbeatResponse(BaseModel):
    """Response for device heartbeat."""
    device_id: str
    status: str
    last_seen: str
    license_status: str | None = None


# ── License Refresh ───────────────────────────────────────────


class LicenseRefreshResponse(BaseModel):
    """Response for POST /api/customer/license/refresh."""
    license: SyncLicenseInfo
    refreshed: bool


# ── Features ──────────────────────────────────────────────────


class FeaturesResponse(BaseModel):
    """Response for GET /api/customer/features."""
    plan: str
    features: list[str]


# ── Device List ───────────────────────────────────────────────


class DeviceListResponse(BaseModel):
    """Response for GET /api/customer/devices."""
    devices: list[SyncDeviceInfo]
    max_devices: int
    active_count: int
    software_status: str | None = None

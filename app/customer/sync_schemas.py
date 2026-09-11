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
    issued_at: str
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
    activated_at: str | None = None
    last_seen: str | None = None
    app_version: str | None = None
    windows_version: str | None = None


class SyncResponse(BaseModel):
    """Full sync response returned by GET /api/customer/sync."""
    customer: SyncCustomerInfo
    subscription: SyncSubscriptionInfo
    license: SyncLicenseInfo | None = None
    features: list[str]
    devices: list[SyncDeviceInfo]
    server_time: str
    server_version: str | None = None


# ── Device Registration ───────────────────────────────────────


class DeviceRegisterRequest(BaseModel):
    """Request body for POST /api/customer/device/register."""
    device_fingerprint: str = Field(..., description="Unique device fingerprint (e.g. HWID)")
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


class DeviceUninstallRequest(BaseModel):
    """Request body for POST /api/customer/device/uninstall."""
    device_fingerprint: str = Field(..., description="Device fingerprint being uninstalled")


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

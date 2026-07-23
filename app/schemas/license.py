"""Pydantic schemas for the License API endpoints."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


# ── Activate ────────────────────────────────────────────────


class ActivateRequest(BaseModel):
    """Request body for POST /api/licenses/activate."""

    email: str = Field(..., description="Email of the license owner")
    license_key: str = Field(..., description="The license key to activate")
    device_fingerprint: str = Field(..., description="Unique hardware fingerprint of the device")
    device_name: str | None = Field(None, description="Human-readable device name")
    app_version: str | None = Field(None, description="Version of the AVS desktop app")
    windows_version: str | None = Field(None, description="Windows OS version")
    product_code: str | None = Field(None, description="Internal code of the product being activated")


class ActivateResponse(BaseModel):
    """Response body for POST /api/licenses/activate."""

    license_status: str = Field(..., description="Current status of the license")
    edition: str = Field(..., description="License plan name (e.g. Monthly, Lifetime)")
    expiry: datetime | None = Field(None, description="License expiry date, if any")
    grace_expiry: datetime | None = Field(None, description="Grace period expiry date, if any")
    remaining_devices: int = Field(..., description="Number of additional devices that can be activated")
    activation_success: bool = Field(..., description="Whether the activation succeeded")
    version_warning: str | None = Field(None, description="Warning message if app version is outdated")
    force_upgrade: bool = Field(False, description="Whether the app must be upgraded to continue")


# ── Validate ────────────────────────────────────────────────


class ValidateRequest(BaseModel):
    """Request body for POST /api/licenses/validate."""

    license_key: str = Field(..., description="The license key to validate")
    device_fingerprint: str = Field(..., description="Fingerprint of the device requesting validation")
    product_code: str | None = Field(None, description="Internal code of the product being validated")
    app_version: str | None = Field(None, description="Version of the app requesting validation")


class ValidateResponse(BaseModel):
    """Response body for POST /api/licenses/validate."""

    valid: bool = Field(..., description="Whether the license is valid for this device")
    edition: str = Field(..., description="License plan name")
    status: str = Field(..., description="Current license status")
    expiry: datetime | None = Field(None, description="License expiry date, if any")
    grace: datetime | None = Field(None, description="Grace period expiry date, if any")
    version_warning: str | None = Field(None, description="Warning message if app version is outdated")
    force_upgrade: bool = Field(False, description="Whether the app must be upgraded to continue")


# ── Deactivate ──────────────────────────────────────────────


class DeactivateRequest(BaseModel):
    """Request body for POST /api/licenses/deactivate."""

    license_key: str = Field(..., description="The license key")
    device_fingerprint: str = Field(..., description="Fingerprint of the device to deactivate")


class DeactivateResponse(BaseModel):
    """Response body for POST /api/licenses/deactivate."""

    success: bool = Field(..., description="Whether deactivation succeeded")
    message: str = Field(..., description="Human-readable result message")


# ── Refresh ─────────────────────────────────────────────────


class RefreshRequest(BaseModel):
    """Request body for POST /api/licenses/refresh."""

    license_key: str = Field(..., description="The license key")
    device_fingerprint: str = Field(..., description="Fingerprint of the device requesting refresh")


class RefreshResponse(BaseModel):
    """Response body for POST /api/licenses/refresh."""

    license_status: str = Field(..., description="Current status of the license")
    edition: str = Field(..., description="License plan name")
    expiry: datetime | None = Field(None, description="License expiry date, if any")
    grace_expiry: datetime | None = Field(None, description="Grace period expiry date, if any")
    max_devices: int = Field(..., description="Maximum devices allowed by the plan")
    active_devices: int = Field(..., description="Number of currently active devices")
    remaining_devices: int = Field(..., description="Number of additional devices that can be activated")


# ── Error ───────────────────────────────────────────────────


class ErrorResponse(BaseModel):
    """Standard error response."""

    detail: str = Field(..., description="Error message")
    error_code: str = Field(..., description="Machine-readable error code")

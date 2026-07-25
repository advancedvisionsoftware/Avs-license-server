"""Pydantic schemas for the License Issuance API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel


# ── Customer Schemas ──────────────────────────────────────────


class LicenseResponse(BaseModel):
    """Customer-facing license response."""
    uuid: str
    license_key: str
    edition: str
    status: str
    issued_at: datetime
    expires_at: datetime | None = None
    signature: str


class LicenseIssueResponse(BaseModel):
    """Response for POST /api/customer/products/{code}/license."""
    license: LicenseResponse
    issued: bool  # True if newly created, False if returning existing


# ── Admin Schemas ─────────────────────────────────────────────


class AdminLicenseResponse(BaseModel):
    """Full license representation (admin view)."""
    id: int
    uuid: str
    license_key: str
    customer_id: str
    entitlement_id: int
    product_id: int
    product_code: str | None = None
    product_name: str | None = None
    edition: str
    status: str
    activation_type: str
    issued_at: datetime
    expires_at: datetime | None = None
    last_refreshed_at: datetime | None = None
    signature: str
    public_metadata: dict[str, Any] | None = None
    private_metadata: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class AdminLicenseListResponse(BaseModel):
    """Paginated list of licenses (admin view)."""
    items: list[AdminLicenseResponse]
    total: int


class ReissueRequest(BaseModel):
    """Request body for admin reissue."""
    license_id: int


class RevokeRequest(BaseModel):
    """Request body for admin revoke."""
    license_id: int

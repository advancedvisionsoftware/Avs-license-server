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
    activation_type: str | None = None
    issuance_type: str | None = None
    issued_at: datetime
    expires_at: datetime | None = None
    signature: str


class LicenseIssueResponse(BaseModel):
    """Response for POST /api/customer/products/{code}/license."""
    license: LicenseResponse
    issued: bool  # True if newly created, False if returning existing


class LicenseRedeemRequest(BaseModel):
    """Request body for POST /api/customer/licenses/redeem."""
    license_key: str


class LicenseRedeemResponse(BaseModel):
    """Response for license redemption."""
    license: LicenseResponse
    redeemed: bool  # True if newly assigned, False if already owned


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


# ── Purchase & Renewal Schemas ────────────────────────────────


class PurchaseRequest(BaseModel):
    """Request body for POST /api/customer/purchase."""
    product_code: str = "optimizer"
    amount: float = 49.99
    currency: str = "USD"
    payment_provider: str = "STRIPE"
    transaction_id: str | None = None
    duration_days: int = 365


class PurchaseResponse(BaseModel):
    """Response for the automatic purchase flow."""
    order: dict[str, Any]
    subscription: dict[str, Any]
    license: dict[str, Any]
    issued: bool


class RenewRequest(BaseModel):
    """Request body for POST /api/customer/subscription/renew."""
    duration_days: int = 365
    amount: float = 49.99
    currency: str = "USD"
    payment_provider: str = "STRIPE"
    transaction_id: str | None = None


class RenewResponse(BaseModel):
    """Response for subscription renewal."""
    subscription: dict[str, Any]
    license: dict[str, Any] | None = None
    order: dict[str, Any]

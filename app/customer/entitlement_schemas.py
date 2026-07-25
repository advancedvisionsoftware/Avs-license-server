"""Pydantic schemas for Customer Entitlements API."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


# ── Enums (string-based for API compatibility) ───────────────


class EditionSchema(BaseModel):
    FREE: str = "FREE"
    PROFESSIONAL: str = "PROFESSIONAL"
    TOTAL_SECURITY: str = "TOTAL_SECURITY"
    ULTIMATE: str = "ULTIMATE"


# ── Admin Schemas ─────────────────────────────────────────────


class EntitlementCreateRequest(BaseModel):
    """Request body for admin creating an entitlement."""

    customer_id: str = Field(..., description="Customer account UUID")
    product_id: int = Field(..., description="Product ID")
    edition: str = Field(..., description="Edition: FREE, PROFESSIONAL, TOTAL_SECURITY, ULTIMATE")
    status: str = Field("ACTIVE", description="Status: ACTIVE, EXPIRED, CANCELLED, PENDING, SUSPENDED")
    source: str = Field("ADMIN", description="Source: AUTO_FREE, PURCHASE, PROMOTION, ADMIN, BUNDLE")
    activation_type: str = Field("LIFETIME", description="ActivationType: LIFETIME, SUBSCRIPTION, TRIAL")
    valid_from: datetime | None = Field(None, description="Start date (defaults to now)")
    valid_until: datetime | None = Field(None, description="End date (null = lifetime)")
    auto_renew: bool = False
    subscription_id: str | None = None
    order_id: str | None = None


class EntitlementUpdateRequest(BaseModel):
    """Request body for admin updating an entitlement."""

    edition: str | None = None
    status: str | None = None
    source: str | None = None
    activation_type: str | None = None
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    auto_renew: bool | None = None
    subscription_id: str | None = None
    order_id: str | None = None


class EntitlementResponse(BaseModel):
    """Full entitlement representation (admin view)."""

    id: int
    uuid: str
    customer_id: str
    product_id: int
    product_name: str | None = None
    product_code: str | None = None
    edition: str
    status: str
    source: str
    activation_type: str
    valid_from: datetime
    valid_until: datetime | None
    auto_renew: bool
    subscription_id: str | None
    order_id: str | None
    created_at: datetime
    updated_at: datetime


# ── Customer Schemas ──────────────────────────────────────────


class CustomerEntitlementResponse(BaseModel):
    """Customer-safe entitlement representation (no admin-only fields like source/order_id)."""

    uuid: str
    product_code: str
    product_name: str
    edition: str
    status: str
    activation_type: str
    valid_from: datetime
    valid_until: datetime | None
    auto_renew: bool


class CustomerEntitlementListResponse(BaseModel):
    """List of customer's entitlements."""

    items: list[CustomerEntitlementResponse]
    total: int

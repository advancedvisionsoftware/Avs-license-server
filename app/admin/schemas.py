"""Pydantic schemas for the Admin Portal API."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


# ── Dashboard ───────────────────────────────────────────────


class DashboardStats(BaseModel):
    total_users: int
    total_licenses: int
    active_licenses: int
    expired_licenses: int
    revoked_licenses: int
    inactive_licenses: int
    devices_activated: int
    recent_activations: list[dict] = Field(default_factory=list)
    recent_audit_events: list[dict] = Field(default_factory=list)


# ── Customer Search ─────────────────────────────────────────


class DeviceSummary(BaseModel):
    id: str
    device_fingerprint: str
    device_name: str | None = None
    status: str
    activated_at: datetime | None = None
    last_seen: datetime | None = None


class LicenseSummary(BaseModel):
    id: str
    license_key: str
    status: str
    plan_name: str
    edition: str
    expiry: datetime | None = None
    grace_expiry: datetime | None = None
    activation_date: datetime | None = None
    max_devices: int
    active_devices: int
    devices: list[DeviceSummary] = Field(default_factory=list)


class CustomerSearchResult(BaseModel):
    user_id: int
    email: str
    first_name: str
    last_name: str
    created_at: datetime
    licenses: list[LicenseSummary] = Field(default_factory=list)


# ── License Management ──────────────────────────────────────


class LicenseStatusUpdate(BaseModel):
    status: str = Field(..., description="New status: active, inactive, revoked, expired")


class LicenseExpiryUpdate(BaseModel):
    expiry_date: datetime = Field(..., description="New expiry date")
    grace_expiry: datetime | None = Field(None, description="New grace expiry date (auto-computed if omitted)")


class LicensePlanUpdate(BaseModel):
    plan_id: int = Field(..., description="ID of the new plan")


class GenerateLicenseRequest(BaseModel):
    email: str = Field(..., description="Customer email (creates user if not found)")
    first_name: str = Field(..., description="Customer first name")
    last_name: str = Field(..., description="Customer last name")
    plan_id: int = Field(..., description="Plan ID for the new license")


class GenerateLicenseResponse(BaseModel):
    license_id: str
    license_key: str
    user_id: int
    email: str
    plan_name: str
    status: str


# ── Audit ───────────────────────────────────────────────────


class AuditEvent(BaseModel):
    id: int
    timestamp: datetime
    action: str
    entity_type: str | None = None
    entity_id: str | None = None
    description: str | None = None
    performed_by: int | None = None
    license_id: str | None = None
    device_id: str | None = None


class AuditSearchResult(BaseModel):
    events: list[AuditEvent] = Field(default_factory=list)
    total: int


# ── Plans ───────────────────────────────────────────────────


class PlanInfo(BaseModel):
    id: int
    name: str
    duration_days: int | None = None
    max_devices: int
    is_active: bool

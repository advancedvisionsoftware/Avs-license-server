"""Pydantic schemas for the Customer Dashboard API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel


# ── Customer Summary ─────────────────────────────────────────


class CustomerSummary(BaseModel):
    id: str
    first_name: str
    last_name: str
    display_name: str | None
    email: str
    phone_number: str
    account_status: str
    email_verified: bool
    phone_verified: bool
    created_at: datetime
    last_login: datetime | None
    plan: str = "FREE"
    plan_status: str = "ACTIVE"
    payment_status: str | None = None
    plan_started_at: datetime | None = None
    plan_expires_at: datetime | None = None


# ── Products ──────────────────────────────────────────────────


class ProductSummary(BaseModel):
    code: str
    name: str
    category: str | None
    platform: str | None
    current_version: str | None
    download_url: str | None
    owned: bool
    edition: str | None
    trial_available: bool
    subscription_available: bool


# ── Downloads ─────────────────────────────────────────────────


class DownloadSummary(BaseModel):
    product: str
    platform: str
    download_url: str
    version: str | None


# ── Account ───────────────────────────────────────────────────


class AccountSummary(BaseModel):
    theme: str | None
    language: str | None
    timezone: str | None
    notification_preferences: dict[str, Any] | None


# ── Dashboard ─────────────────────────────────────────────────


class DashboardResponse(BaseModel):
    customer: CustomerSummary
    products: list[ProductSummary]
    licenses: list[dict[str, Any]]
    devices: list[dict[str, Any]]
    downloads: list[DownloadSummary]
    account: AccountSummary
    my_license: dict[str, Any] | None = None
    software_status: str | None = None

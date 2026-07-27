"""Pydantic schemas for customer-facing product catalog endpoints."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class ProductDownloadResponse(BaseModel):
    """Public download info for a product on a specific platform."""

    platform: str
    download_url: str
    file_size: str | None = None
    version: str | None = None


class ProductResponse(BaseModel):
    """Customer-safe product representation — no admin-only fields."""

    uuid: str
    code: str
    name: str
    short_name: str | None = None
    description: str | None = None
    category: str | None = None
    product_type: str | None = None
    edition: str | None = None
    current_version: str | None = None
    platform: str | None = None
    download_url: str | None = None
    icon: str | None = None
    is_free: bool = False
    supports_trial: bool = False
    supports_subscription: bool = False
    max_devices: int = 1
    downloads: list[ProductDownloadResponse] = []
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ProductListResponse(BaseModel):
    """Paginated list of public products."""

    items: list[ProductResponse]
    total: int

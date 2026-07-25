"""Pydantic schemas for the Product Manifest / Release API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel


# ── Admin Schemas ─────────────────────────────────────────────


class ReleaseCreateRequest(BaseModel):
    """Request body for creating a product release."""
    product_id: int
    version: str
    release_channel: str = "STABLE"
    platform: str = "WINDOWS_X64"
    release_notes: str | None = None
    download_url: str | None = None
    sha256_checksum: str | None = None
    file_size: int | None = None
    minimum_supported_version: str | None = None
    force_update: bool = False
    published: bool = False


class ReleaseUpdateRequest(BaseModel):
    """Request body for updating a product release. All fields optional."""
    version: str | None = None
    release_channel: str | None = None
    platform: str | None = None
    release_notes: str | None = None
    download_url: str | None = None
    sha256_checksum: str | None = None
    file_size: int | None = None
    minimum_supported_version: str | None = None
    force_update: bool | None = None
    published: bool | None = None


class ReleaseResponse(BaseModel):
    """Full release representation (admin view)."""
    id: int
    uuid: str
    product_id: int
    product_code: str | None = None
    product_name: str | None = None
    version: str
    release_channel: str
    platform: str
    release_notes: str | None = None
    download_url: str | None = None
    sha256_checksum: str | None = None
    file_size: int | None = None
    minimum_supported_version: str | None = None
    force_update: bool
    published: bool
    published_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ReleaseListResponse(BaseModel):
    """Paginated list of releases."""
    items: list[ReleaseResponse]
    total: int


# ── Customer Manifest Schema ──────────────────────────────────


class ProductManifestResponse(BaseModel):
    """Customer-facing product manifest — single source of truth for updates."""
    product_code: str
    product_name: str
    current_version: str
    minimum_supported_version: str | None = None
    release_channel: str
    platform: str
    download_url: str | None = None
    sha256: str | None = None
    file_size: int | None = None
    release_notes: str | None = None
    force_update: bool
    published_at: datetime | None = None

"""Pydantic response schemas for the AVS License Server."""

from __future__ import annotations

from pydantic import BaseModel


class ServiceInfo(BaseModel):
    """Response model for the root endpoint."""

    service: str
    version: str
    status: str


class HealthStatus(BaseModel):
    """Response model for the health endpoint."""

    status: str
    database_connected: bool = False
    migration_version: str | None = None
    version: str = "1.0.0"

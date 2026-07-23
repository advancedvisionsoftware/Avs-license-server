"""API route definitions for the AVS License Server."""

from __future__ import annotations

from fastapi import APIRouter

from app import __version__
from app.config.settings import get_settings
from app.schemas.common import HealthStatus, ServiceInfo

router = APIRouter()


@router.get("/", response_model=ServiceInfo)
def root() -> ServiceInfo:
    """Return basic service metadata."""
    return ServiceInfo(
        service=get_settings().APP_NAME,
        version=__version__,
        status="running",
    )


@router.get("/health", response_model=HealthStatus)
def health() -> HealthStatus:
    """Simple liveness probe."""
    return HealthStatus(status="healthy")

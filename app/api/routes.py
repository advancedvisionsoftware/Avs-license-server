"""API route definitions for the AVS License Server."""

from __future__ import annotations

from fastapi import APIRouter

from app import __version__
from app.config.settings import get_settings
from app.database.health import check_database_connected, get_migration_version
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
    """Liveness probe with database connectivity and migration info."""
    db_connected = check_database_connected()
    migration_version = get_migration_version() if db_connected else None

    return HealthStatus(
        status="healthy" if db_connected else "degraded",
        database_connected=db_connected,
        migration_version=migration_version,
        version=__version__,
    )

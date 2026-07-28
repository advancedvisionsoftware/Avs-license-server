"""Customer Configuration REST API routes.

Provides a single endpoint for the desktop application to fetch the
complete aggregated customer configuration.

Endpoints:
  GET /api/customer/configuration — Returns the full versioned configuration
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.customer.capability_schemas import CapabilitiesSection, CapabilityInfo
from app.customer.configuration_schemas import (
    ApplicationPreferencesSection,
    CustomerConfigurationResponse,
    MaintenanceScheduleConfig,
    MaintenanceSchedulerSection,
    NotificationPreferencesSection,
    PlaceholderSection,
)
from app.customer.configuration_service import ConfigurationService
from app.customer.dependencies import get_current_customer
from app.database.dependencies import get_db
from app.models.customer_account import CustomerAccount

logger = logging.getLogger("avs_license_server.config_api")

router = APIRouter(prefix="/api/customer", tags=["Customer Configuration"])


@router.get(
    "/configuration",
    response_model=CustomerConfigurationResponse,
    summary="Get aggregated customer configuration",
)
def get_configuration(
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> CustomerConfigurationResponse:
    """Return the full aggregated configuration for the authenticated customer.

    This is the single endpoint the desktop application calls to get all
    customer settings — maintenance schedules, app preferences, notification
    preferences, and future modules.

    The response includes:
    - version: Incremented on every configuration change
    - updated_at: Timestamp of the last change
    - checksum: SHA-256 hash for efficient change detection

    The desktop app can cache this and compare version/checksum on subsequent
    calls to determine whether it needs to apply updates.
    """
    service = ConfigurationService(db)
    config_record = service.get_configuration(current)
    config = config_record.config

    # ── Parse sections from the stored config dict ────────────
    maintenance_section = MaintenanceSchedulerSection(
        schedules=[
            MaintenanceScheduleConfig(**s) for s in config.get("maintenance_scheduler", {}).get("schedules", [])
        ]
    )

    app_prefs_data = config.get("application_preferences", {})
    app_prefs = ApplicationPreferencesSection(**app_prefs_data)

    notif_data = config.get("notification_preferences", {})
    notif_prefs = NotificationPreferencesSection(**notif_data)

    return CustomerConfigurationResponse(
        version=config_record.version,
        updated_at=config_record.updated_at,
        checksum=config_record.checksum,
        maintenance_scheduler=maintenance_section,
        application_preferences=app_prefs,
        notification_preferences=notif_prefs,
        # Placeholders
        ai_settings=PlaceholderSection(**config.get("ai_settings", {"status": "not_implemented"})),
        cleaning_preferences=PlaceholderSection(**config.get("cleaning_preferences", {"status": "not_implemented"})),
        privacy_settings=PlaceholderSection(**config.get("privacy_settings", {"status": "not_implemented"})),
        browser_cleaning_preferences=PlaceholderSection(**config.get("browser_cleaning_preferences", {"status": "not_implemented"})),
        startup_optimization=PlaceholderSection(**config.get("startup_optimization", {"status": "not_implemented"})),
        # Capabilities
        capabilities=CapabilitiesSection(
            available=[CapabilityInfo(**c) for c in config.get("capabilities", {}).get("available", [])],
            locked=[CapabilityInfo(**c) for c in config.get("capabilities", {}).get("locked", [])],
            upcoming=[CapabilityInfo(**c) for c in config.get("capabilities", {}).get("upcoming", [])],
        ),
    )

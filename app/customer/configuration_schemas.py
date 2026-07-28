"""Pydantic schemas for the Customer Configuration API.

Defines the shape of the aggregated configuration object returned by
GET /api/customer/configuration.

The schema is designed to be extensible — future modules add new sections
without breaking existing consumers. The desktop app only reads the fields
it understands and ignores unknown ones.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.customer.capability_schemas import CapabilitiesSection


# ── Active sections (implemented now) ─────────────────────────


class MaintenanceScheduleConfig(BaseModel):
    """A single maintenance schedule in the configuration payload."""

    id: str
    name: str
    enabled: bool
    frequency: str
    timezone: str
    schedule_time: str
    day_of_week: int | None = None
    day_of_month: int | None = None
    custom_interval_hours: int | None = None
    tasks: list[str]
    device_id: str | None = None
    last_run_at: datetime | None = None
    next_run_at: datetime | None = None


class MaintenanceSchedulerSection(BaseModel):
    """Maintenance scheduler section of the configuration."""

    schedules: list[MaintenanceScheduleConfig] = Field(default_factory=list)


class ApplicationPreferencesSection(BaseModel):
    """Application-level preferences (theme, language, timezone, etc.)."""

    theme: str = Field("system", description="UI theme: light, dark, or system")
    language: str | None = Field(None, description="BCP 47 language tag")
    timezone: str | None = Field(None, description="IANA timezone identifier")
    country: str | None = Field(None, description="ISO 3166-1 alpha-2 country code")
    update_channel: str = Field("stable", description="Update channel: stable, beta, or canary")


class NotificationPreferencesSection(BaseModel):
    """Notification preferences (email, SMS, push, etc.)."""

    marketing_email_consent: bool = False
    marketing_sms_consent: bool = False
    channels: dict[str, Any] = Field(
        default_factory=dict,
        description="Channel-specific opt-ins (e.g. {'email': true, 'push': false})",
    )


# ── Placeholder sections (future modules) ─────────────────────


class PlaceholderSection(BaseModel):
    """Placeholder for a future configuration module.

    Returns an empty object with a 'status' field indicating the module
    is not yet implemented. This keeps the schema stable for the desktop
    app — when the module is implemented, the placeholder is replaced
    with the real schema without breaking the overall structure.
    """

    status: str = Field("not_implemented", description="Module implementation status")


# ── Top-level configuration ───────────────────────────────────


class CustomerConfigurationResponse(BaseModel):
    """The full aggregated configuration returned to the desktop app.

    Versioning:
        - version: Monotonically increasing integer. Incremented on every
          configuration change. The desktop app compares this with its
          cached version to detect changes.
        - updated_at: Timestamp of the last configuration change.
        - checksum: SHA-256 hash of the config JSON. Optional alternative
          to version for change detection.

    Future sync flow:
        1. Desktop app calls GET /api/customer/configuration
        2. Compares version/checksum with local cache
        3. If different, downloads and applies the new config
        4. Reports success back to the server (future endpoint)
    """

    version: int = Field(..., description="Configuration version number")
    updated_at: datetime = Field(..., description="Last configuration update timestamp")
    checksum: str | None = Field(None, description="SHA-256 hash of the config payload")

    # ── Active sections ──────────────────────────────────────
    maintenance_scheduler: MaintenanceSchedulerSection = Field(default_factory=MaintenanceSchedulerSection)
    application_preferences: ApplicationPreferencesSection = Field(default_factory=ApplicationPreferencesSection)
    notification_preferences: NotificationPreferencesSection = Field(default_factory=NotificationPreferencesSection)

    # ── Placeholder sections (future modules) ────────────────
    ai_settings: PlaceholderSection = Field(default_factory=PlaceholderSection)
    cleaning_preferences: PlaceholderSection = Field(default_factory=PlaceholderSection)
    privacy_settings: PlaceholderSection = Field(default_factory=PlaceholderSection)
    browser_cleaning_preferences: PlaceholderSection = Field(default_factory=PlaceholderSection)
    startup_optimization: PlaceholderSection = Field(default_factory=PlaceholderSection)

    # ── Capabilities (feature access control) ────────────────
    capabilities: CapabilitiesSection = Field(default_factory=CapabilitiesSection)

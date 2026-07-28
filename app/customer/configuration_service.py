"""Configuration Service for the AVS License Server.

Aggregates customer settings from multiple sources into a single versioned
configuration object. The desktop application requests this single object
instead of calling multiple feature-specific APIs.

Architecture:
    ┌─────────────────────────────────────────────┐
    │           ConfigurationService               │
    │  Aggregates:                                 │
    │    • Maintenance schedules (from DB)         │
    │    • Application preferences (from account)  │
    │    • Notification preferences (from account) │
    │    • Future modules (placeholders)           │
    │  Manages:                                    │
    │    • Version incrementing                    │
    │    • Checksum computation                    │
    │    • Persistence to customer_configurations  │
    └─────────────────────────────────────────────┘

Future sync flow (not implemented yet):
    1. Desktop calls GET /api/customer/configuration
    2. Compares version/checksum with local cache
    3. If different, applies the new config
    4. Reports success (future endpoint)
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone as dt_timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.customer.capability_service import CapabilityService
from app.customer.maintenance_repository import MaintenanceScheduleRepository
from app.models.customer_account import CustomerAccount
from app.models.customer_configuration import CustomerConfiguration
from app.models.maintenance_schedule import MaintenanceSchedule

logger = logging.getLogger("avs_license_server.config_service")


class ConfigurationService:
    """Aggregates customer configuration from multiple sources."""

    def __init__(self, db: Session):
        self.db = db
        self.schedule_repo = MaintenanceScheduleRepository(db)
        self.capability_service = CapabilityService(db)

    def get_configuration(self, customer: CustomerAccount) -> CustomerConfiguration:
        """Build and return the full configuration for a customer.

        If no configuration record exists, creates one with version 1.
        Rebuilds the config JSON from current data sources on each call
        and persists if the content has changed (version increment).
        """
        config_record = self._get_or_create_config_record(customer.id)
        new_config = self._build_config_dict(customer)
        new_checksum = self._compute_checksum(new_config)

        if config_record.checksum != new_checksum:
            config_record.config = new_config
            config_record.checksum = new_checksum
            config_record.version += 1
            config_record.updated_at = datetime.now(dt_timezone.utc)
            self.db.commit()
            self.db.refresh(config_record)
            logger.info(
                "Configuration updated: customer=%s, version=%d",
                customer.id,
                config_record.version,
            )

        return config_record

    def _get_or_create_config_record(self, customer_id: str) -> CustomerConfiguration:
        """Get the existing config record or create a new one."""
        record = self.db.execute(
            select(CustomerConfiguration).where(
                CustomerConfiguration.customer_id == customer_id
            )
        ).scalar_one_or_none()

        if record is None:
            record = CustomerConfiguration(
                customer_id=customer_id,
                version=0,
                config={},
                checksum=None,
            )
            self.db.add(record)
            self.db.flush()

        return record

    def _build_config_dict(self, customer: CustomerAccount) -> dict:
        """Aggregate all configuration sources into a single dict."""
        # ── Maintenance schedules ───────────────────────────────
        schedules = self.schedule_repo.list_by_customer(customer.id)
        schedule_configs = [
            {
                "id": s.id,
                "name": s.name,
                "enabled": s.enabled,
                "frequency": s.frequency,
                "timezone": s.timezone,
                "schedule_time": s.schedule_time,
                "day_of_week": s.day_of_week,
                "day_of_month": s.day_of_month,
                "custom_interval_hours": s.custom_interval_hours,
                "tasks": s.tasks,
                "device_id": s.device_id,
                "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
                "next_run_at": s.next_run_at.isoformat() if s.next_run_at else None,
            }
            for s in schedules
        ]

        # ── Application preferences ─────────────────────────────
        app_prefs = {
            "theme": customer.theme_preference or "system",
            "language": customer.preferred_language,
            "timezone": customer.timezone,
            "country": customer.country,
            "update_channel": "stable",
        }

        # ── Notification preferences ────────────────────────────
        notif_prefs = {
            "marketing_email_consent": customer.marketing_email_consent,
            "marketing_sms_consent": customer.marketing_sms_consent,
            "channels": customer.notification_preferences or {},
        }

        # ── Capabilities ───────────────────────────────────────
        available = self.capability_service.list_available(customer)
        locked = self.capability_service.list_locked(customer)
        upcoming = self.capability_service.list_upcoming()

        capabilities = {
            "available": [c.model_dump() for c in available],
            "locked": [c.model_dump() for c in locked],
            "upcoming": [c.model_dump() for c in upcoming],
        }

        # ── Assemble full configuration ─────────────────────────
        return {
            "maintenance_scheduler": {
                "schedules": schedule_configs,
            },
            "application_preferences": app_prefs,
            "notification_preferences": notif_prefs,
            # ── Placeholder sections (future modules) ────────────
            "ai_settings": {"status": "not_implemented"},
            "cleaning_preferences": {"status": "not_implemented"},
            "privacy_settings": {"status": "not_implemented"},
            "browser_cleaning_preferences": {"status": "not_implemented"},
            "startup_optimization": {"status": "not_implemented"},
            # ── Capabilities ───────────────────────────────────────
            "capabilities": capabilities,
        }

    @staticmethod
    def _compute_checksum(config: dict) -> str:
        """Compute SHA-256 hash of the config JSON for change detection."""
        config_json = json.dumps(config, sort_keys=True, default=str)
        return hashlib.sha256(config_json.encode("utf-8")).hexdigest()

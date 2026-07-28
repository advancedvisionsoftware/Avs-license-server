"""Service layer for Maintenance Schedules.

Contains business rules, validation, and audit logging.
The API layer calls this service — never the repository directly.
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.customer.maintenance_repository import MaintenanceScheduleRepository
from app.customer.maintenance_schemas import (
    MAX_SCHEDULES_PER_CUSTOMER,
    ScheduleCreate,
    ScheduleUpdate,
    VALID_FREQUENCIES,
)
from app.models.audit_log import AuditLog
from app.models.maintenance_schedule import MaintenanceSchedule

logger = logging.getLogger("avs_license_server.maintenance_service")


class MaintenanceScheduleService:
    """Business logic for maintenance schedules."""

    def __init__(self, db: Session):
        self.repo = MaintenanceScheduleRepository(db)
        self.db = db

    def list_schedules(self, customer_id: str) -> list[MaintenanceSchedule]:
        """Return all schedules for a customer."""
        return self.repo.list_by_customer(customer_id)

    def get_schedule(
        self, schedule_id: str, customer_id: str
    ) -> MaintenanceSchedule | None:
        """Return a schedule by ID, verifying ownership."""
        return self.repo.get_by_id_and_customer(schedule_id, customer_id)

    def create_schedule(
        self, customer_id: str, data: ScheduleCreate
    ) -> MaintenanceSchedule:
        """Create a new schedule with validation.

        Raises:
            ValueError: If validation fails (max schedules, invalid frequency, etc.)
        """
        # Check max schedules limit
        count = self.repo.count_by_customer(customer_id)
        if count >= MAX_SCHEDULES_PER_CUSTOMER:
            raise ValueError(
                f"Maximum number of schedules ({MAX_SCHEDULES_PER_CUSTOMER}) reached."
            )

        # Validate frequency-specific fields
        self._validate_frequency_fields(data.frequency, data.day_of_week, data.day_of_month, data.custom_interval_hours)

        schedule = self.repo.create(
            customer_id=customer_id,
            name=data.name,
            enabled=data.enabled,
            frequency=data.frequency,
            timezone=data.timezone,
            schedule_time=data.schedule_time,
            day_of_week=data.day_of_week,
            day_of_month=data.day_of_month,
            custom_interval_hours=data.custom_interval_hours,
            device_id=data.device_id,
            tasks=data.tasks,
        )

        self._audit(
            action="maintenance_schedule_created",
            entity_id=schedule.id,
            performed_by=customer_id,
            description=f"Schedule '{schedule.name}' created",
        )

        self.db.commit()
        self.db.refresh(schedule)
        logger.info("Schedule created: id=%s, customer=%s, name=%s", schedule.id, customer_id, schedule.name)
        return schedule

    def update_schedule(
        self,
        schedule_id: str,
        customer_id: str,
        data: ScheduleUpdate,
    ) -> MaintenanceSchedule | None:
        """Update an existing schedule.

        Returns None if the schedule is not found or doesn't belong to the customer.
        Raises ValueError for validation failures.
        """
        schedule = self.repo.get_by_id_and_customer(schedule_id, customer_id)
        if schedule is None:
            return None

        # Validate frequency-specific fields if frequency is being updated
        frequency = data.frequency if data.frequency is not None else schedule.frequency
        day_of_week = data.day_of_week if data.day_of_week is not None else schedule.day_of_week
        day_of_month = data.day_of_month if data.day_of_month is not None else schedule.day_of_month
        custom_interval_hours = (
            data.custom_interval_hours if data.custom_interval_hours is not None else schedule.custom_interval_hours
        )
        self._validate_frequency_fields(frequency, day_of_week, day_of_month, custom_interval_hours)

        update_data = data.model_dump(exclude_unset=True)
        if update_data:
            self.repo.update(schedule, **update_data)

        self._audit(
            action="maintenance_schedule_updated",
            entity_id=schedule.id,
            performed_by=customer_id,
            description=f"Schedule '{schedule.name}' updated",
        )

        self.db.commit()
        self.db.refresh(schedule)
        logger.info("Schedule updated: id=%s, customer=%s", schedule_id, customer_id)
        return schedule

    def delete_schedule(
        self, schedule_id: str, customer_id: str
    ) -> bool:
        """Delete a schedule. Returns True if deleted, False if not found."""
        schedule = self.repo.get_by_id_and_customer(schedule_id, customer_id)
        if schedule is None:
            return False

        self._audit(
            action="maintenance_schedule_deleted",
            entity_id=schedule.id,
            performed_by=customer_id,
            description=f"Schedule '{schedule.name}' deleted",
        )

        self.repo.delete(schedule)
        self.db.commit()
        logger.info("Schedule deleted: id=%s, customer=%s", schedule_id, customer_id)
        return True

    def toggle_schedule(
        self, schedule_id: str, customer_id: str, enabled: bool
    ) -> MaintenanceSchedule | None:
        """Enable or disable a schedule."""
        schedule = self.repo.get_by_id_and_customer(schedule_id, customer_id)
        if schedule is None:
            return None

        self.repo.update(schedule, enabled=enabled)

        action = "maintenance_schedule_enabled" if enabled else "maintenance_schedule_disabled"
        self._audit(
            action=action,
            entity_id=schedule.id,
            performed_by=customer_id,
            description=f"Schedule '{schedule.name}' {'enabled' if enabled else 'disabled'}",
        )

        self.db.commit()
        self.db.refresh(schedule)
        return schedule

    # ── Private helpers ───────────────────────────────────────

    def _validate_frequency_fields(
        self,
        frequency: str,
        day_of_week: int | None,
        day_of_month: int | None,
        custom_interval_hours: int | None,
    ) -> None:
        """Validate that frequency-specific fields are set correctly."""
        if frequency not in VALID_FREQUENCIES:
            raise ValueError(f"Invalid frequency: {frequency}")

        if frequency == "weekly" and day_of_week is None:
            raise ValueError("day_of_week is required for weekly frequency")

        if frequency == "monthly" and day_of_month is None:
            raise ValueError("day_of_month is required for monthly frequency")

        if frequency == "custom" and custom_interval_hours is None:
            raise ValueError("custom_interval_hours is required for custom frequency")

    def _audit(
        self,
        action: str,
        entity_id: str,
        performed_by: str,
        description: str,
    ) -> None:
        """Create an audit log entry."""
        entry = AuditLog(
            action=action,
            entity_type="maintenance_schedule",
            entity_id=entity_id,
            performed_by=performed_by,
            description=description,
        )
        self.db.add(entry)

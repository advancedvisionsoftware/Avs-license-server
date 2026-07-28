"""Repository layer for Maintenance Schedules.

Abstracts all database operations for maintenance schedules.
The service layer calls this repository — never the ORM directly.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone as dt_timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.maintenance_schedule import MaintenanceSchedule

logger = logging.getLogger("avs_license_server.maintenance_repo")


class MaintenanceScheduleRepository:
    """Data access layer for maintenance schedules."""

    def __init__(self, db: Session):
        self.db = db

    def list_by_customer(self, customer_id: str) -> list[MaintenanceSchedule]:
        """Return all schedules for a customer, ordered by created_at desc."""
        result = self.db.execute(
            select(MaintenanceSchedule)
            .where(MaintenanceSchedule.customer_id == customer_id)
            .order_by(MaintenanceSchedule.created_at.desc())
        )
        return list(result.scalars().all())

    def get_by_id(self, schedule_id: str) -> MaintenanceSchedule | None:
        """Return a schedule by ID, or None if not found."""
        return self.db.execute(
            select(MaintenanceSchedule).where(MaintenanceSchedule.id == schedule_id)
        ).scalar_one_or_none()

    def get_by_id_and_customer(
        self, schedule_id: str, customer_id: str
    ) -> MaintenanceSchedule | None:
        """Return a schedule by ID only if it belongs to the customer."""
        return self.db.execute(
            select(MaintenanceSchedule).where(
                MaintenanceSchedule.id == schedule_id,
                MaintenanceSchedule.customer_id == customer_id,
            )
        ).scalar_one_or_none()

    def count_by_customer(self, customer_id: str) -> int:
        """Return the number of schedules for a customer."""
        result = self.db.execute(
            select(func.count()).select_from(MaintenanceSchedule).where(
                MaintenanceSchedule.customer_id == customer_id
            )
        )
        return result.scalar_one()

    def create(self, customer_id: str, **kwargs) -> MaintenanceSchedule:
        """Create a new schedule."""
        now = datetime.now(dt_timezone.utc)
        schedule = MaintenanceSchedule(
            customer_id=customer_id,
            created_at=now,
            updated_at=now,
            **kwargs,
        )
        self.db.add(schedule)
        self.db.flush()
        return schedule

    def update(
        self, schedule: MaintenanceSchedule, **kwargs
    ) -> MaintenanceSchedule:
        """Update an existing schedule in-place."""
        for key, value in kwargs.items():
            if hasattr(schedule, key) and value is not None:
                setattr(schedule, key, value)
        schedule.updated_at = datetime.now(dt_timezone.utc)
        self.db.flush()
        return schedule

    def delete(self, schedule: MaintenanceSchedule) -> None:
        """Delete a schedule."""
        self.db.delete(schedule)
        self.db.flush()

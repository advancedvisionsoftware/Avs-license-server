"""Pydantic schemas for the Maintenance Scheduler API.

These schemas define the request/response shapes for all CRUD endpoints.
They are independent of the ORM model and can evolve separately.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


FrequencyType = Literal["daily", "weekly", "monthly", "custom"]

VALID_TASKS = frozenset({
    "junk_cleaning",
    "browser_cleaning",
    "registry_cleaning",
    "recycle_bin",
    "temp_files",
})

VALID_FREQUENCIES = frozenset({"daily", "weekly", "monthly", "custom"})

MAX_SCHEDULES_PER_CUSTOMER = 50
MAX_TASKS_PER_SCHEDULE = 20


class ScheduleCreate(BaseModel):
    """Request body for POST /maintenance/schedules."""

    name: str = Field(..., min_length=1, max_length=100, description="Schedule name")
    enabled: bool = Field(True, description="Whether the schedule is active")
    frequency: FrequencyType = Field(..., description="Schedule frequency")
    timezone: str = Field("UTC", max_length=50, description="IANA timezone identifier")
    schedule_time: str = Field("03:00", max_length=5, description="Time of day in HH:mm format")
    day_of_week: int | None = Field(None, ge=0, le=6, description="Day of week (0=Sun, 6=Sat)")
    day_of_month: int | None = Field(None, ge=1, le=31, description="Day of month (1-31)")
    custom_interval_hours: int | None = Field(None, ge=1, le=168, description="Custom interval in hours")
    device_id: str | None = Field(None, description="Target device ID (null = all devices)")
    tasks: list[str] = Field(..., min_length=1, max_length=MAX_TASKS_PER_SCHEDULE, description="Task identifiers")

    @field_validator("tasks")
    @classmethod
    def validate_tasks(cls, v: list[str]) -> list[str]:
        invalid = [t for t in v if t not in VALID_TASKS]
        if invalid:
            raise ValueError(f"Invalid task types: {invalid}. Valid tasks: {sorted(VALID_TASKS)}")
        return v

    @field_validator("schedule_time")
    @classmethod
    def validate_time(cls, v: str) -> str:
        parts = v.split(":")
        if len(parts) != 2:
            raise ValueError("Time must be in HH:mm format")
        try:
            h, m = int(parts[0]), int(parts[1])
        except ValueError:
            raise ValueError("Time must be in HH:mm format")
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError("Time must be valid (00:00 to 23:59)")
        return f"{h:02d}:{m:02d}"


class ScheduleUpdate(BaseModel):
    """Request body for PUT /maintenance/schedules/{id}."""

    name: str | None = Field(None, min_length=1, max_length=100)
    enabled: bool | None = None
    frequency: FrequencyType | None = None
    timezone: str | None = Field(None, max_length=50)
    schedule_time: str | None = Field(None, max_length=5)
    day_of_week: int | None = Field(None, ge=0, le=6)
    day_of_month: int | None = Field(None, ge=1, le=31)
    custom_interval_hours: int | None = Field(None, ge=1, le=168)
    device_id: str | None = None
    tasks: list[str] | None = Field(None, min_length=1, max_length=MAX_TASKS_PER_SCHEDULE)

    @field_validator("tasks")
    @classmethod
    def validate_tasks(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return v
        invalid = [t for t in v if t not in VALID_TASKS]
        if invalid:
            raise ValueError(f"Invalid task types: {invalid}. Valid tasks: {sorted(VALID_TASKS)}")
        return v

    @field_validator("schedule_time")
    @classmethod
    def validate_time(cls, v: str | None) -> str | None:
        if v is None:
            return v
        parts = v.split(":")
        if len(parts) != 2:
            raise ValueError("Time must be in HH:mm format")
        try:
            h, m = int(parts[0]), int(parts[1])
        except ValueError:
            raise ValueError("Time must be in HH:mm format")
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError("Time must be valid (00:00 to 23:59)")
        return f"{h:02d}:{m:02d}"


class ScheduleResponse(BaseModel):
    """Response model for a single schedule."""

    id: str
    customer_id: str
    device_id: str | None = None
    name: str
    enabled: bool
    frequency: str
    timezone: str
    schedule_time: str
    day_of_week: int | None = None
    day_of_month: int | None = None
    custom_interval_hours: int | None = None
    tasks: list[str]
    created_at: datetime
    updated_at: datetime
    last_run_at: datetime | None = None
    next_run_at: datetime | None = None


class ScheduleListResponse(BaseModel):
    """Response model for a list of schedules."""

    schedules: list[ScheduleResponse]
    total: int


class MessageResponse(BaseModel):
    """Generic message response."""

    message: str

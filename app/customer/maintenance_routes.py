"""Maintenance Scheduler REST API routes.

All endpoints are prefixed with /api/customer/maintenance and require
customer authentication via Bearer token.

Endpoints:
  GET    /api/customer/maintenance/schedules
  GET    /api/customer/maintenance/schedules/{id}
  POST   /api/customer/maintenance/schedules
  PUT    /api/customer/maintenance/schedules/{id}
  DELETE /api/customer/maintenance/schedules/{id}
  PATCH  /api/customer/maintenance/schedules/{id}/enable
  PATCH  /api/customer/maintenance/schedules/{id}/disable
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.customer.dependencies import get_current_customer
from app.customer.maintenance_schemas import (
    MessageResponse,
    ScheduleCreate,
    ScheduleListResponse,
    ScheduleResponse,
    ScheduleUpdate,
)
from app.customer.maintenance_service import MaintenanceScheduleService
from app.database.dependencies import get_db
from app.models.customer_account import CustomerAccount

logger = logging.getLogger("avs_license_server.maintenance_api")

router = APIRouter(prefix="/api/customer/maintenance", tags=["Maintenance Scheduler"])


def _to_response(schedule) -> ScheduleResponse:
    """Convert an ORM model to a ScheduleResponse."""
    return ScheduleResponse(
        id=schedule.id,
        customer_id=schedule.customer_id,
        device_id=schedule.device_id,
        name=schedule.name,
        enabled=schedule.enabled,
        frequency=schedule.frequency,
        timezone=schedule.timezone,
        schedule_time=schedule.schedule_time,
        day_of_week=schedule.day_of_week,
        day_of_month=schedule.day_of_month,
        custom_interval_hours=schedule.custom_interval_hours,
        tasks=schedule.tasks,
        created_at=schedule.created_at,
        updated_at=schedule.updated_at,
        last_run_at=schedule.last_run_at,
        next_run_at=schedule.next_run_at,
    )


@router.get(
    "/schedules",
    response_model=ScheduleListResponse,
    summary="List all maintenance schedules",
)
def list_schedules(
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> ScheduleListResponse:
    """Return all maintenance schedules for the authenticated customer."""
    service = MaintenanceScheduleService(db)
    schedules = service.list_schedules(current.id)
    return ScheduleListResponse(
        schedules=[_to_response(s) for s in schedules],
        total=len(schedules),
    )


@router.get(
    "/schedules/{schedule_id}",
    response_model=ScheduleResponse,
    summary="Get a single maintenance schedule",
    responses={404: {"description": "Schedule not found"}},
)
def get_schedule(
    schedule_id: str,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> ScheduleResponse:
    """Return a single maintenance schedule by ID."""
    service = MaintenanceScheduleService(db)
    schedule = service.get_schedule(schedule_id, current.id)
    if schedule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found.")
    return _to_response(schedule)


@router.post(
    "/schedules",
    response_model=ScheduleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new maintenance schedule",
    responses={
        400: {"description": "Validation error"},
        422: {"description": "Invalid input data"},
    },
)
def create_schedule(
    body: ScheduleCreate,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> ScheduleResponse:
    """Create a new maintenance schedule for the authenticated customer."""
    service = MaintenanceScheduleService(db)
    try:
        schedule = service.create_schedule(current.id, body)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _to_response(schedule)


@router.put(
    "/schedules/{schedule_id}",
    response_model=ScheduleResponse,
    summary="Update a maintenance schedule",
    responses={
        404: {"description": "Schedule not found"},
        400: {"description": "Validation error"},
    },
)
def update_schedule(
    schedule_id: str,
    body: ScheduleUpdate,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> ScheduleResponse:
    """Update an existing maintenance schedule."""
    service = MaintenanceScheduleService(db)
    try:
        schedule = service.update_schedule(schedule_id, current.id, body)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if schedule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found.")
    return _to_response(schedule)


@router.delete(
    "/schedules/{schedule_id}",
    response_model=MessageResponse,
    summary="Delete a maintenance schedule",
    responses={404: {"description": "Schedule not found"}},
)
def delete_schedule(
    schedule_id: str,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Delete a maintenance schedule."""
    service = MaintenanceScheduleService(db)
    deleted = service.delete_schedule(schedule_id, current.id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found.")
    return MessageResponse(message="Schedule deleted successfully.")


@router.patch(
    "/schedules/{schedule_id}/enable",
    response_model=ScheduleResponse,
    summary="Enable a maintenance schedule",
    responses={404: {"description": "Schedule not found"}},
)
def enable_schedule(
    schedule_id: str,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> ScheduleResponse:
    """Enable a maintenance schedule."""
    service = MaintenanceScheduleService(db)
    schedule = service.toggle_schedule(schedule_id, current.id, enabled=True)
    if schedule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found.")
    return _to_response(schedule)


@router.patch(
    "/schedules/{schedule_id}/disable",
    response_model=ScheduleResponse,
    summary="Disable a maintenance schedule",
    responses={404: {"description": "Schedule not found"}},
)
def disable_schedule(
    schedule_id: str,
    current: CustomerAccount = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> ScheduleResponse:
    """Disable a maintenance schedule."""
    service = MaintenanceScheduleService(db)
    schedule = service.toggle_schedule(schedule_id, current.id, enabled=False)
    if schedule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found.")
    return _to_response(schedule)

"""License API routes for the AVS License Server."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database.dependencies import get_db
from app.schemas.license import (
    ActivateRequest,
    ActivateResponse,
    DeactivateRequest,
    DeactivateResponse,
    ErrorResponse,
    RefreshRequest,
    RefreshResponse,
    ValidateRequest,
    ValidateResponse,
)
from app.services.license_service import (
    activate_license,
    deactivate_license,
    refresh_license,
    validate_license,
)

router = APIRouter(prefix="/api/licenses", tags=["Licenses"])


@router.post(
    "/activate",
    response_model=ActivateResponse,
    status_code=status.HTTP_200_OK,
    summary="Activate a license on a device",
    description=(
        "Activates a license key for a specific device. "
        "The email must match the license owner. "
        "The device fingerprint must be unique. "
        "Maximum device count is enforced by the license plan."
    ),
    responses={
        403: {"model": ErrorResponse, "description": "Email mismatch, revoked, expired, or wrong device"},
        404: {"model": ErrorResponse, "description": "License not found"},
        409: {"model": ErrorResponse, "description": "Maximum devices reached"},
    },
)
def activate(
    request: ActivateRequest,
    db: Session = Depends(get_db),
) -> ActivateResponse:
    return activate_license(
        db,
        email=request.email,
        license_key=request.license_key,
        device_fingerprint=request.device_fingerprint,
        device_name=request.device_name,
        app_version=request.app_version,
        windows_version=request.windows_version,
        product_code=request.product_code,
    )


@router.post(
    "/validate",
    response_model=ValidateResponse,
    status_code=status.HTTP_200_OK,
    summary="Validate a license for a device",
    description=(
        "Checks whether a license key is valid and the device is registered. "
        "Returns the license status, edition, expiry, and grace period."
    ),
    responses={
        403: {"model": ErrorResponse, "description": "Wrong device, revoked, or expired"},
        404: {"model": ErrorResponse, "description": "License not found"},
    },
)
def validate(
    request: ValidateRequest,
    db: Session = Depends(get_db),
) -> ValidateResponse:
    return validate_license(
        db,
        license_key=request.license_key,
        device_fingerprint=request.device_fingerprint,
        product_code=request.product_code,
        app_version=request.app_version,
    )


@router.post(
    "/deactivate",
    response_model=DeactivateResponse,
    status_code=status.HTTP_200_OK,
    summary="Deactivate a device from a license",
    description=(
        "Deactivates the specified device from the license. "
        "Only the specified device is affected — other devices remain active."
    ),
    responses={
        404: {"model": ErrorResponse, "description": "License or device not found"},
    },
)
def deactivate(
    request: DeactivateRequest,
    db: Session = Depends(get_db),
) -> DeactivateResponse:
    return deactivate_license(
        db,
        license_key=request.license_key,
        device_fingerprint=request.device_fingerprint,
    )


@router.post(
    "/refresh",
    response_model=RefreshResponse,
    status_code=status.HTTP_200_OK,
    summary="Refresh license information for a device",
    description=(
        "Returns the latest license information including status, edition, "
        "expiry, device counts, and remaining slots."
    ),
    responses={
        403: {"model": ErrorResponse, "description": "Wrong device"},
        404: {"model": ErrorResponse, "description": "License not found"},
    },
)
def refresh(
    request: RefreshRequest,
    db: Session = Depends(get_db),
) -> RefreshResponse:
    return refresh_license(
        db,
        license_key=request.license_key,
        device_fingerprint=request.device_fingerprint,
    )

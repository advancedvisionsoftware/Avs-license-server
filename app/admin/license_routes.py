"""Admin API routes for Entitlement License management.

CRUD endpoints for managing entitlement-based licenses. Separate from the
existing /admin/api/licenses endpoints which operate on the legacy licenses
table tied to User/LicensePlan.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.admin.auth import admin_write_guard, is_authenticated
from app.customer.license_schemas import (
    AdminLicenseListResponse,
    AdminLicenseResponse,
    ReissueRequest,
    RevokeRequest,
)
from app.customer.license_service import LicenseService
from app.database.dependencies import get_db

# admin_write_guard enforces the viewer/support role contract — this
# router is mounted outside admin_router so it needs its own dependency.
router = APIRouter(
    prefix="/admin/api/e-licenses",
    tags=["Admin License Issuance"],
    dependencies=[Depends(admin_write_guard)],
)


@router.get("", response_model=AdminLicenseListResponse)
async def list_licenses(
    request: Request,
    customer_id: str | None = None,
    product_id: int | None = None,
    edition: str | None = None,
    license_status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """List all entitlement licenses with optional filters."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = LicenseService.listLicenses(
        db,
        customer_id=customer_id,
        product_id=product_id,
        edition=edition,
        status=license_status,
        limit=limit,
        offset=offset,
    )
    return JSONResponse(result)


@router.get("/{license_id}", response_model=AdminLicenseResponse)
async def get_license(
    request: Request,
    license_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Get a single license by ID."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        return JSONResponse(LicenseService.getLicense(db, license_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/reissue", response_model=AdminLicenseResponse)
async def reissue_license(
    request: Request,
    body: ReissueRequest,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Revoke an existing license and issue a new one for the same entitlement."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = LicenseService.reissue(db, body.license_id)
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse(result)


@router.post("/revoke", response_model=AdminLicenseResponse)
async def revoke_license(
    request: Request,
    body: RevokeRequest,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Revoke a license."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = LicenseService.revoke(db, body.license_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return JSONResponse(result)

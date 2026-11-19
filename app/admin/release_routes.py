"""Admin API routes for Product Release management (product_releases table).

CRUD endpoints for managing product releases that power the Product Manifest API.
Separate from the existing /admin/api/releases endpoints which operate on the
older ``releases`` table.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.admin.auth import admin_write_guard, is_authenticated
from app.customer.release_schemas import (
    ReleaseCreateRequest,
    ReleaseListResponse,
    ReleaseResponse,
    ReleaseUpdateRequest,
)
from app.customer.release_service import ReleaseService
from app.database.dependencies import get_db

router = APIRouter(
    prefix="/admin/api/product-releases",
    tags=["Admin Release Management"],
    dependencies=[Depends(admin_write_guard)],
)


@router.get("", response_model=ReleaseListResponse)
async def list_product_releases(
    request: Request,
    product_id: int | None = None,
    version: str | None = None,
    platform: str | None = None,
    release_channel: str | None = None,
    published: bool | None = None,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """List all product releases with optional filters."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = ReleaseService.list_releases(
        db,
        product_id=product_id,
        version=version,
        platform=platform,
        release_channel=release_channel,
        published=published,
        limit=limit,
        offset=offset,
    )
    return JSONResponse(result)


@router.get("/{release_id}", response_model=ReleaseResponse)
async def get_product_release(
    request: Request,
    release_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Get a single product release by ID."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        return JSONResponse(ReleaseService.get_release(db, release_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("", response_model=ReleaseResponse, status_code=status.HTTP_201_CREATED)
async def create_product_release(
    request: Request,
    body: ReleaseCreateRequest,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Create a new product release."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = ReleaseService.create_release(
            db,
            product_id=body.product_id,
            version=body.version,
            release_channel=body.release_channel,
            platform=body.platform,
            release_notes=body.release_notes,
            download_url=body.download_url,
            sha256_checksum=body.sha256_checksum,
            file_size=body.file_size,
            minimum_supported_version=body.minimum_supported_version,
            force_update=body.force_update,
            published=body.published,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(result, status_code=201)


@router.put("/{release_id}", response_model=ReleaseResponse)
async def update_product_release(
    request: Request,
    release_id: int,
    body: ReleaseUpdateRequest,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Update a product release. Only provided fields are changed."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    kwargs = body.model_dump(exclude_none=True)
    try:
        result = ReleaseService.update_release(db, release_id, **kwargs)
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse(result)


@router.delete("/{release_id}")
async def delete_product_release(
    request: Request,
    release_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Delete a product release."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = ReleaseService.delete_release(db, release_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return JSONResponse(result)


@router.post("/{release_id}/publish", response_model=ReleaseResponse)
async def publish_product_release(
    request: Request,
    release_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Mark a product release as published."""
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        result = ReleaseService.publish_release(db, release_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return JSONResponse(result)

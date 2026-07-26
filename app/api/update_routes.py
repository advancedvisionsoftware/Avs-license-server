"""Public Update API routes for the AVS License Server.

Provides endpoints for the desktop SDK to check for updates and download releases.
Uses the ProductRelease system (not the legacy Release table).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.customer.release_service import ReleaseService
from app.database.dependencies import get_db

router = APIRouter(prefix="/api/update", tags=["Updates"])


@router.get("/check")
async def check_for_update(
    product_code: str = Query(..., description="Internal code of the product"),
    current_version: str = Query(..., description="Current app version"),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Check if an update is available for a product.

    Returns the latest published STABLE release manifest for the product.
    """
    manifest = ReleaseService.get_manifest(db, product_code)
    if manifest is None:
        return JSONResponse(
            {
                "product_found": False,
                "update_available": False,
                "latest_version": None,
                "download_url": None,
                "release_notes": None,
            },
            status_code=404,
        )

    # Compare versions
    from app.admin.service import _parse_version_tuple
    current_ver = _parse_version_tuple(current_version)
    latest_ver = _parse_version_tuple(manifest["current_version"])
    update_available = latest_ver > current_ver

    return JSONResponse({
        "product_found": True,
        "product_name": manifest["product_name"],
        "update_available": update_available,
        "latest_version": manifest["current_version"],
        "current_version": current_version,
        "download_url": manifest.get("download_url"),
        "sha256": manifest.get("sha256"),
        "release_notes": manifest.get("release_notes"),
        "file_size": manifest.get("file_size"),
        "force_update": manifest.get("force_update", False),
        "published_at": manifest.get("published_at"),
    })

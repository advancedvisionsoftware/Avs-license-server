"""Public Update API routes for the AVS License Server.

Provides endpoints for the desktop SDK to check for updates and download releases.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.admin import service as admin_service
from app.database.dependencies import get_db

router = APIRouter(prefix="/api/update", tags=["Updates"])


@router.get("/check")
async def check_for_update(
    product_code: str = Query(..., description="Internal code of the product"),
    current_version: str = Query(..., description="Current app version"),
    channel: str = Query("stable", description="Release channel (stable, beta, preview, internal)"),
    architecture: str = Query("x64", description="Architecture (x64, arm64, both)"),
    windows_version: str | None = Query(None, description="Windows OS version"),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Check if an update is available for a product.

    Returns update information including latest version, download URL, SHA256,
    release notes, and whether the update is mandatory or critical.
    """
    result = admin_service.check_for_update(
        db,
        product_code=product_code,
        current_version=current_version,
        channel=channel,
        architecture=architecture,
        windows_version=windows_version,
    )
    return JSONResponse(result)


@router.get("/download/{release_id}", response_model=None)
async def download_release(
    request: Request,
    release_id: int,
    device_fingerprint: str | None = Query(None),
    app_version: str | None = Query(None),
    windows_version: str | None = Query(None),
    architecture: str | None = Query(None),
    db: Session = Depends(get_db),
) -> JSONResponse | RedirectResponse:
    """Download a release installer.

    Tracks the download event and redirects to the download URL.
    """
    try:
        release = admin_service.get_release(db, release_id)
    except ValueError:
        return JSONResponse(
            {"detail": "Release not found", "error_code": "RELEASE_NOT_FOUND"},
            status_code=404,
        )

    if release["status"] != "published":
        return JSONResponse(
            {"detail": "Release is not available for download", "error_code": "RELEASE_NOT_AVAILABLE"},
            status_code=403,
        )

    if not release["download_url"]:
        return JSONResponse(
            {"detail": "No download URL available for this release", "error_code": "NO_DOWNLOAD_URL"},
            status_code=404,
        )

    # Track the download
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    admin_service.track_download(
        db,
        release_id,
        device_fingerprint=device_fingerprint,
        ip_address=client_ip,
        user_agent=user_agent,
        app_version=app_version,
        windows_version=windows_version,
        architecture=architecture,
    )

    return RedirectResponse(url=release["download_url"], status_code=302)

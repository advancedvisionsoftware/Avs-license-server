"""Public Settings API routes for the AVS License Server.

Provides endpoints for AVS desktop applications to retrieve branding,
company information, and default configuration without admin authentication.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.admin import service as admin_service
from app.database.dependencies import get_db

router = APIRouter(prefix="/api/settings", tags=["Public Settings"])


@router.get("/branding")
async def public_branding(db: Session = Depends(get_db)) -> JSONResponse:
    """Return branding and company information for desktop applications."""
    return JSONResponse(admin_service.get_public_branding(db))


@router.get("/defaults")
async def public_defaults(db: Session = Depends(get_db)) -> JSONResponse:
    """Return license, product, and update defaults for desktop applications."""
    return JSONResponse(admin_service.get_public_defaults(db))


@router.get("/features")
async def public_feature_flags(db: Session = Depends(get_db)) -> JSONResponse:
    """Return feature flags indicating which AVS products are enabled."""
    return JSONResponse(admin_service.get_feature_flags(db))

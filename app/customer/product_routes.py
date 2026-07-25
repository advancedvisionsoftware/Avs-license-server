"""Customer-facing product catalog routes — read-only, public endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.customer.product_schemas import ProductListResponse, ProductResponse
from app.customer.product_service import get_product_by_code, list_public_products
from app.customer.release_schemas import ProductManifestResponse
from app.customer.release_service import ReleaseService
from app.database.dependencies import get_db

router = APIRouter(prefix="/api/products", tags=["Product Catalog"])


@router.get("", response_model=ProductListResponse)
async def list_products(db: Session = Depends(get_db)) -> ProductListResponse:
    """Return all active public products."""
    items = list_public_products(db)
    return ProductListResponse(items=items, total=len(items))


@router.get("/{code}", response_model=ProductResponse)
async def get_product(code: str, db: Session = Depends(get_db)) -> ProductResponse:
    """Return a single active product by its code."""
    data = get_product_by_code(db, code)
    if data is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    return ProductResponse(**data)


@router.get("/{code}/manifest", response_model=ProductManifestResponse)
async def get_product_manifest(code: str, db: Session = Depends(get_db)) -> ProductManifestResponse:
    """Return the product manifest — latest published STABLE release info.

    This is the single source of truth for desktop update checks, website
    download pages, and the future auto-updater.

    Returns 404 if the product is not found or no published STABLE release exists.
    """
    manifest = ReleaseService.get_manifest(db, code)
    if manifest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No published release found for this product",
        )
    return ProductManifestResponse(**manifest)

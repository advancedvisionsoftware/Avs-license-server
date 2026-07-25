"""FastAPI application factory for the AVS License Server."""

from __future__ import annotations

from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware

from app import __version__
from app.admin.routes import router as admin_router
from app.admin.license_routes import router as admin_license_router
from app.admin.release_routes import router as admin_release_router
from app.api.license_routes import router as license_router
from app.api.routes import router
from app.api.settings_routes import router as settings_router
from app.api.update_routes import router as update_router
from app.config.logging import setup_logging
from app.config.settings import get_settings
from app.customer.routes import router as customer_router
from app.customer.product_routes import router as product_router


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()
    setup_logging()

    app = FastAPI(
        title=settings.APP_NAME,
        version=__version__,
        description="Backend service for issuing and validating AVS licenses.",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    app.add_middleware(SessionMiddleware, secret_key=settings.ADMIN_SECRET_KEY)

    app.include_router(router)
    app.include_router(license_router)
    app.include_router(update_router)
    app.include_router(settings_router)
    app.include_router(admin_router)
    app.include_router(admin_license_router)
    app.include_router(admin_release_router)
    app.include_router(customer_router)
    app.include_router(product_router)

    return app


app = create_app()

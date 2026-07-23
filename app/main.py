"""FastAPI application factory for the AVS License Server."""

from __future__ import annotations

from fastapi import FastAPI

from app import __version__
from app.api.routes import router
from app.config.logging import setup_logging
from app.config.settings import get_settings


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

    app.include_router(router)

    return app


app = create_app()

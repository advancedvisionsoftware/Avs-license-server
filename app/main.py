"""FastAPI application factory for the AVS License Server."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app import __version__
from app.admin.routes import router as admin_router
from app.admin.license_routes import router as admin_license_router
from app.admin.release_routes import router as admin_release_router
from app.api.routes import router
from app.api.settings_routes import router as settings_router
from app.api.update_routes import router as update_router
from app.config.logging import setup_logging
from app.config.settings import get_settings
from app.customer.routes import router as customer_router
from app.customer.product_routes import router as product_router
from app.database.connection import engine
from app.database.schema_check import validate_schema

log = logging.getLogger("avs_license_server")


@asynccontextmanager
async def _lifespan(app: FastAPI):
    # Validate database schema matches ORM models before serving requests.
    # This catches missing columns/tables early instead of causing HTTP 500s.
    # Runs at app startup (after test fixtures have run migrations).
    validate_schema(engine)
    yield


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
        lifespan=_lifespan,
    )

    # ── CORS ──────────────────────────────────────────────────
    # Parse allowed origins from the CORS_ALLOWED_ORIGINS env var.
    # Default: https://www.avsshield.com,https://avsshield.com
    cors_origins = [
        origin.strip()
        for origin in settings.CORS_ALLOWED_ORIGINS.split(",")
        if origin.strip()
    ]
    log.info("CORS allowed origins: %s", cors_origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Electron CORS workaround ──────────────────────────────
    # Electron renderer makes requests from file:// protocol which sends
    # Origin: null or no Origin header. Standard CORS middleware rejects these.
    # We add a middleware that injects CORS headers for non-browser requests
    # (Electron desktop app, Postman, curl) that don't send a browser Origin.
    from starlette.middleware.base import BaseHTTPMiddleware

    class ElectronCorsMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            response = await call_next(request)
            origin = request.headers.get("origin")
            # Allow requests with no Origin (desktop apps, curl) or Origin: null (Electron file://)
            if not origin or origin == "null":
                response.headers["Access-Control-Allow-Origin"] = "*"
                response.headers["Access-Control-Allow-Methods"] = "*"
                response.headers["Access-Control-Allow-Headers"] = "*"
            return response

    app.add_middleware(ElectronCorsMiddleware)

    app.add_middleware(SessionMiddleware, secret_key=settings.ADMIN_SECRET_KEY)

    app.include_router(router)
    app.include_router(update_router)
    app.include_router(settings_router)
    app.include_router(admin_router)
    app.include_router(admin_license_router)
    app.include_router(admin_release_router)
    app.include_router(customer_router)
    app.include_router(product_router)

    return app


app = create_app()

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
from app.threat_intel.routes import router as threat_intel_router
from app.licenses.routes import router as licenses_router
from app.scam_reports.routes import router as scam_reports_router
from app.config.logging import setup_logging
from app.config.settings import get_settings
from app.customer.routes import router as customer_router
from app.customer.routes import portal_router as customer_portal_router
from app.customer.product_routes import router as product_router
from app.customer.maintenance_routes import router as maintenance_router
from app.customer.configuration_routes import router as configuration_router
from app.customer.stripe_routes import router as stripe_router
from app.database.connection import engine
from app.database.schema_check import validate_schema

log = logging.getLogger("avs_license_server")


def _run_migrations() -> None:
    """Apply pending Alembic migrations (idempotent).

    Runs on every app boot so deployments self-migrate — required on
    platforms without shell access (e.g. Render free tier). Safe to
    run repeatedly: ``upgrade head`` is a no-op when already current.
    """
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    ini_path = Path(__file__).resolve().parents[1] / "alembic.ini"
    cfg = Config(str(ini_path))
    cfg.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[1] / "alembic"),
    )
    command.upgrade(cfg, "head")
    log.info("Alembic migrations applied (head)")


def _check_email_config(settings) -> None:
    """Warn loudly at boot if email verification is on but SMTP is unusable.

    A missing or placeholder SMTP_PASSWORD makes ``_send_email`` fail (or
    silently skip), so accounts get created but verification emails never
    arrive — leaving new users stuck on the verify screen. Surfacing it at
    startup makes the misconfiguration obvious in the deploy logs.
    """
    if not settings.EMAIL_VERIFICATION_REQUIRED:
        return
    user = settings.SMTP_USERNAME
    pw = settings.SMTP_PASSWORD or ""
    placeholder = (
        not pw.strip()
        or "..." in pw
        or "your" in pw.lower()
        or "changeme" in pw.lower()
        or "example" in pw.lower()
    )
    if not user or placeholder:
        log.warning(
            "EMAIL_VERIFICATION_REQUIRED=true but SMTP is not configured "
            "(SMTP_USERNAME=%r, SMTP_PASSWORD=%s). Verification emails will "
            "NOT be sent and new users will be stuck on the verify screen. "
            "Set real SMTP credentials in the environment.",
            user,
            "<unset>" if not pw.strip() else "<placeholder>",
        )
    else:
        log.info(
            "Email verification enabled — SMTP %s:%s as %s (from %s)",
            settings.SMTP_HOST, settings.SMTP_PORT, user, settings.SMTP_FROM_EMAIL,
        )


def _check_secret_defaults(settings) -> None:
    """Refuse to boot in non-dev environments with placeholder secrets.

    A forgotten env var would otherwise mean a forgeable JWT secret, a
    forgeable admin session cookie, and a public admin/admin123 login.
    """
    if settings.APP_ENV in ("development", "test"):
        return
    placeholders = []
    if settings.ADMIN_PASSWORD == "admin123":
        placeholders.append("ADMIN_PASSWORD")
    if settings.ADMIN_SECRET_KEY == "avs-admin-secret-change-in-production":
        placeholders.append("ADMIN_SECRET_KEY")
    if settings.JWT_SECRET_KEY == "avs-jwt-secret-change-in-production":
        placeholders.append("JWT_SECRET_KEY")
    if placeholders:
        raise RuntimeError(
            f"Refusing to start with placeholder secrets: {', '.join(placeholders)}. "
            "Set real values via environment variables."
        )


@asynccontextmanager
async def _lifespan(app: FastAPI):
    _check_secret_defaults(get_settings())
    # Apply pending migrations, then validate the database schema
    # matches ORM models before serving requests. This catches missing
    # columns/tables early instead of causing HTTP 500s.
    try:
        _run_migrations()
    except Exception:
        log.exception("Alembic migration failed on startup")
        raise
    validate_schema(engine)
    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()
    setup_logging()
    _check_email_config(settings)

    app = FastAPI(
        title=settings.APP_NAME,
        version=__version__,
        description="Backend service for issuing and validating AVS licenses.",
        # API docs expose the full admin surface — dev only.
        docs_url="/docs" if settings.APP_DEBUG else None,
        redoc_url="/redoc" if settings.APP_DEBUG else None,
        openapi_url="/openapi.json" if settings.APP_DEBUG else None,
        lifespan=_lifespan,
    )

    # ── CORS ──────────────────────────────────────────────────
    # Parse allowed origins from the CORS_ALLOWED_ORIGINS env var.
    # Default: https://www.avsshield.com,https://avsshield.com
    # Include "null" for Electron desktop app (file:// protocol sends Origin: null)
    cors_origins = [
        origin.strip()
        for origin in settings.CORS_ALLOWED_ORIGINS.split(",")
        if origin.strip()
    ]
    # "null" (sandboxed iframes / file://) is only safe without cookies —
    # gate it behind an explicit opt-in rather than always-on.
    if getattr(settings, "CORS_ALLOW_NULL_ORIGIN", False) and "null" not in cors_origins:
        cors_origins.append("null")
    log.info("CORS allowed origins: %s", cors_origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Admin-Token", "X-Requested-With"],
    )

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.ADMIN_SECRET_KEY,
        https_only=settings.ADMIN_SESSION_HTTPS_ONLY,
        same_site="lax",
    )

    app.include_router(router)
    app.include_router(update_router)
    app.include_router(threat_intel_router)
    app.include_router(scam_reports_router)
    app.include_router(licenses_router)
    app.include_router(settings_router)
    app.include_router(admin_router)
    app.include_router(admin_license_router)
    app.include_router(admin_release_router)
    app.include_router(customer_router)
    app.include_router(customer_portal_router)
    app.include_router(product_router)
    app.include_router(maintenance_router)
    app.include_router(configuration_router)
    app.include_router(stripe_router)

    return app


app = create_app()

"""Application settings loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for the AVS License Server."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Application ──────────────────────────────────────────
    APP_NAME: str = "AVS License Server"
    APP_VERSION: str = "1.0.0"
    APP_ENV: str = "development"
    APP_DEBUG: bool = False
    # Emit the admin session cookie with Secure. Keep True behind the TLS
    # terminator; tests over http:// need it False.
    ADMIN_SESSION_HTTPS_ONLY: bool = True
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000

    # ── Database ─────────────────────────────────────────────
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_USER: str = "avs"
    DB_PASSWORD: str = "avs_secret"
    DB_NAME: str = "avs_license"
    DATABASE_URL: str | None = None

    # ── Admin Portal ─────────────────────────────────────────
    # Placeholder defaults only work when APP_ENV=development — see
    # _check_secret_defaults() in app.main, which refuses to boot with
    # them in any other environment.
    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD: str = "admin123"
    ADMIN_SECRET_KEY: str = "avs-admin-secret-change-in-production"

    # ── Customer Auth (JWT) ──────────────────────────────────
    JWT_SECRET_KEY: str = "avs-jwt-secret-change-in-production"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    CUSTOMER_RATE_LIMIT_MAX_ATTEMPTS: int = 5
    CUSTOMER_RATE_LIMIT_LOCK_MINUTES: int = 15
    CUSTOMER_TOKEN_EXPIRE_HOURS: int = 24
    PASSWORD_MIN_LENGTH: int = 8

    # ── Email Verification ───────────────────────────────────
    # When False (MVP default), new customers are created with ACTIVE status
    # and can log in immediately without email verification.
    # Set to True once email service is configured.
    EMAIL_VERIFICATION_REQUIRED: bool = False

    # ── SMTP / Email ─────────────────────────────────────────
    # Accept both SMTP_USERNAME/SMTP_PASSWORD and the shorter
    # SMTP_USER/SMTP_PASS so the same credentials work whether the
    # deploy env uses either naming convention.
    SMTP_HOST: str = "smtp.resend.com"
    SMTP_PORT: int = 587
    SMTP_USERNAME: str | None = Field(
        default=None, validation_alias=AliasChoices("SMTP_USERNAME", "SMTP_USER")
    )
    SMTP_PASSWORD: str | None = Field(
        default=None, validation_alias=AliasChoices("SMTP_PASSWORD", "SMTP_PASS")
    )
    SMTP_USE_TLS: bool = True
    SMTP_FROM_EMAIL: str = "noreply@avsshield.com"
    SMTP_FROM_NAME: str = "AVS AI Shield"
    # Base URL for links in emails (e.g., reset password, verify email)
    WEBSITE_URL: str = "https://www.avsshield.com"

    # ── CORS ────────────────────────────────────────────────
    CORS_ALLOWED_ORIGINS: str = "https://www.avsshield.com,https://avsshield.com"
    # Opt-in only: "null" covers sandboxed iframes/file:// pages and is
    # unsafe combined with cookie credentials — enable only if required.
    CORS_ALLOW_NULL_ORIGIN: bool = False

    # ── Logging ──────────────────────────────────────────────
    LOG_LEVEL: str = "INFO"

    # ── License Signing ──────────────────────────────────────
    LICENSE_SIGNING_ALGORITHM: str = "RS256"
    LICENSE_PRIVATE_KEY_PATH: str | None = None
    LICENSE_PUBLIC_KEY_PATH: str | None = None
    LICENSE_PRIVATE_KEY: str | None = None
    LICENSE_PUBLIC_KEY: str | None = None
    LICENSE_KEY_PREFIX: str = "AVS"

    # ── Stripe Payments ──────────────────────────────────────
    STRIPE_SECRET_KEY: str | None = None
    # Test/development only — skips Stripe verification on /purchase and
    # /subscription/renew when no secret key is configured. MUST stay false
    # in production (a purchase must prove a paid Stripe transaction).
    ALLOW_UNVERIFIED_PURCHASES: bool = False
    STRIPE_WEBHOOK_SECRET: str | None = None
    STRIPE_PRICE_YEARLY: str | None = None   # price_... for $39.99/year
    STRIPE_PRICE_MONTHLY: str | None = None  # price_... for $4.99/month

    # ── File Storage ─────────────────────────────────────────
    STORAGE_BACKEND: str = "local"
    STORAGE_LOCAL_PATH: str = "./storage/releases"
    STORAGE_BASE_URL: str | None = None

    # S3 / Cloudflare R2
    S3_ACCESS_KEY: str | None = None
    S3_SECRET_KEY: str | None = None
    S3_BUCKET: str | None = None
    S3_REGION: str = "us-east-1"
    S3_ENDPOINT_URL: str | None = None

    # Azure Blob
    AZURE_CONNECTION_STRING: str | None = None
    AZURE_CONTAINER: str | None = None

    # Google Cloud Storage
    GCS_PROJECT_ID: str | None = None
    GCS_BUCKET: str | None = None
    GCS_CREDENTIALS_PATH: str | None = None

    # Threat Intel (Scam Shield feed pipeline)
    # Ed25519 private key (PEM) used to sign client bundles. Without it
    # the pipeline stays read-only: no bundles are published and the
    # /api/threat-intel/bundle endpoint returns 503.
    THREAT_INTEL_ENABLED: bool = True
    THREAT_INTEL_PRIVATE_KEY: str | None = None
    # Bearer token protecting POST /api/threat-intel/refresh (cron/admin).
    # When unset the refresh endpoint is disabled (503).
    THREAT_INTEL_ADMIN_TOKEN: str | None = None
    THREAT_INTEL_REFRESH_SECONDS: int = 6 * 3600
    THREAT_INTEL_PHISHTANK_API_KEY: str | None = None

    @property
    def sqlalchemy_url(self) -> str:
        """Return the SQLAlchemy database URL.

        Falls back to building one from individual DB_* fields
        when DATABASE_URL is not explicitly set.

        Accepts both ``postgresql://`` and ``postgresql+psycopg2://``
        prefixes — the former is normalised to the latter so that
        SQLAlchemy always uses the psycopg2 driver.
        """
        if self.DATABASE_URL:
            url = self.DATABASE_URL
            if url.startswith("postgresql://"):
                url = "postgresql+psycopg2://" + url[len("postgresql://"):]
            return url
        return (
            f"postgresql+psycopg2://{self.DB_USER}:{self.DB_PASSWORD}"
            f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
        )


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()

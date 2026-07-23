"""Application settings loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache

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
    APP_DEBUG: bool = True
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
    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD: str = "admin123"
    ADMIN_SECRET_KEY: str = "avs-admin-secret-change-in-production"

    # ── Logging ──────────────────────────────────────────────
    LOG_LEVEL: str = "INFO"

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

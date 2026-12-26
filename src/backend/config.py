"""Environment-driven application settings (never stores hardcoded production secrets)."""

from __future__ import annotations

import logging
import os
import secrets
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# Process-local ephemeral fallback for local dev/testing ONLY when JWT_SECRET_KEY is unset.
_DEV_EPHEMERAL_SECRET = secrets.token_urlsafe(32)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "ShelfSense — Retail Demand Forecasting & Reorder"
    app_env: str = "development"  # development | test | production
    database_url: str = "sqlite:///./artifacts/retail_app.db"
    redis_url: str = ""  # Optional Redis cache & rate-limit server (e.g. redis://127.0.0.1:6380/0)
    object_storage_dir: str = "./artifacts/uploads"
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24

    cors_origins: str = "http://localhost:8501,http://127.0.0.1:8501"
    max_upload_mb: int = 25

    enable_scheduler: bool = False
    scheduler_cron_hour: int = 2
    scheduler_cron_minute: int = 0

    payment_mode: str = "test"  # Hard-guarded to test mode unless allow_live_payments=True
    allow_live_payments: bool = False
    payment_webhook_secret: str = ""

    forecast_default_engine: str = "auto"  # auto | lightgbm | sklearn_hgb
    forecast_default_horizon: int = 28

    def normalized_database_url(self) -> str:
        """Convert postgres:// or postgresql:// URLs to an importable driver dialect."""
        url = self.database_url
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql://", 1)
        if url.startswith("postgresql://") and "+psycopg" not in url and "+asyncpg" not in url:
            # Prefer psycopg v3 if its C/binary wrapper actually imports, else psycopg2
            try:
                import psycopg  # noqa: F401

                return url.replace("postgresql://", "postgresql+psycopg://", 1)
            except Exception:
                return url.replace("postgresql://", "postgresql+psycopg2://", 1)
        return url

    def resolved_jwt_secret(self) -> str:
        if self.jwt_secret_key:
            return self.jwt_secret_key
        if self.app_env.lower() == "production":
            raise RuntimeError("JWT_SECRET_KEY environment variable must be set in production.")
        logger.warning("JWT_SECRET_KEY not set; using ephemeral dev secret for this process.")
        return _DEV_EPHEMERAL_SECRET

    def resolved_webhook_secret(self) -> str:
        if self.payment_webhook_secret:
            return self.payment_webhook_secret
        return f"test_whsec_{self.resolved_jwt_secret()[:16]}"

    def validate_payment_mode(self) -> None:
        if self.payment_mode.lower() != "test" and not self.allow_live_payments:
            raise RuntimeError(
                "Live payment mode is blocked. Keep PAYMENT_MODE=test unless approved."
            )

    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.validate_payment_mode()
    return settings
